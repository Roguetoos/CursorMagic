"""指针主题包：只读解析 zip 里的 Install.inf 与 .cur/.ani；导入时把 zip 移入统一主题包文件夹。

主题库只记录包引用与预览，生成尺寸时再按需从包内读取对应角色文件。
安全约定：INF 只当纯文本解析，绝不执行其中的 CopyFiles / AddReg / RunOnce 等指令。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import struct
import threading
import time
import zipfile
from pathlib import Path

from PIL import Image

from . import cursor_build
from .win32 import ROLE_ORDER

# [Strings] 里常见键名 → 角色
STRING_KEY_TO_ROLE = {
    "pointer": "Arrow", "arrow": "Arrow", "normal": "Arrow",
    "help": "Help",
    "working": "AppStarting", "work": "AppStarting", "appstarting": "AppStarting",
    "busy": "Wait", "wait": "Wait",
    "precision": "Crosshair", "crosshair": "Crosshair", "cross": "Crosshair",
    "text": "IBeam", "ibeam": "IBeam",
    "hand": "NWPen", "handwriting": "NWPen", "nwpen": "NWPen",
    "unavailable": "No", "unavail": "No", "no": "No",
    "vert": "SizeNS", "vertical": "SizeNS", "sizens": "SizeNS",
    "horz": "SizeWE", "horizontal": "SizeWE", "sizewe": "SizeWE",
    "dgn1": "SizeNWSE", "diag1": "SizeNWSE", "sizenwse": "SizeNWSE",
    "dgn2": "SizeNESW", "diag2": "SizeNESW", "sizenesw": "SizeNESW",
    "move": "SizeAll", "sizeall": "SizeAll",
    "alternate": "UpArrow", "uparrow": "UpArrow",
    "link": "Hand",
    "pin": "Pin", "person": "Person",
}

# 文件名启发式（按优先级）；短于 3 个字符的关键词要求整名相等
_FILENAME_HINTS = [
    ("AppStarting", ["appstarting", "working", "work"]),
    ("Crosshair", ["precision", "crosshair", "cross"]),
    ("IBeam", ["ibeam", "text"]),
    ("NWPen", ["nwpen", "handwriting", "pen"]),
    ("SizeNWSE", ["sizenwse", "diagonal1", "diag1", "dgn1", "nwse"]),
    ("SizeNESW", ["sizenesw", "diagonal2", "diag2", "dgn2", "nesw"]),
    ("SizeNS", ["sizens", "vertical", "vert"]),
    ("SizeWE", ["sizewe", "horizontal", "horz"]),
    ("SizeAll", ["sizeall", "move"]),
    ("UpArrow", ["uparrow", "alternate"]),
    ("No", ["unavailable", "unavail", "forbidden", "disabled", "no"]),
    ("Help", ["help", "question"]),
    ("Pin", ["pin"]),
    ("Person", ["person"]),
    ("Hand", ["link", "hand"]),
    ("Arrow", ["normal", "arrow", "default"]),
    ("Wait", ["busy", "wait", "loading"]),
]


class PackError(Exception):
    pass


# ----------------------------------------------------------------------
# INF 文本解析
# ----------------------------------------------------------------------

def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _split_fields(line: str) -> list[str]:
    """按逗号切分 INF 行，双引号内的逗号不切。"""
    out, buf, inq, i = [], [], False, 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if inq and i + 1 < len(line) and line[i + 1] == '"':
                buf.append('"')
                i += 2
                continue
            inq = not inq
            i += 1
            continue
        if ch == "," and not inq:
            out.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    out.append("".join(buf).strip())
    return out


def _parse_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1].strip().lower()
            sections.setdefault(cur, [])
            continue
        if cur is not None:
            sections[cur].append(line)
    return sections


def _parse_inf(text: str):
    sections = _parse_sections(text)
    strings: dict[str, str] = {}
    for line in sections.get("strings", []):
        if "=" in line:
            k, v = line.split("=", 1)
            strings[k.strip().lower()] = v.strip().strip('"')

    scheme = strings.get("scheme_name") or strings.get("scheme") or ""

    def subst(s: str) -> str:
        def rep(m: re.Match) -> str:
            key = m.group(1).lower()
            if key.isdigit():  # %10% 之类的目录编号
                return ""
            return strings.get(key, m.group(0))
        return re.sub(r"%([^%]+)%", rep, s)

    role_files: dict[str, str] = {}

    def add(role: str, filename: str) -> None:
        fn = subst(filename).strip().strip('"').replace("/", "\\").split("\\")[-1]
        if fn.lower().endswith((".ani", ".cur")):
            role_files.setdefault(role, fn)

    # 1) [Wreg] 之类：HKCU,"Control Panel\Cursors","Arrow",0x00020000,"%10%\%CUR_DIR%\%pointer%"
    for lines in sections.values():
        for line in lines:
            low = line.lower()
            if "control panel\\cursors" not in low or "schemes" in low:
                continue
            f = _split_fields(line.lstrip('"'))
            f = [x.strip('"') for x in f]
            if len(f) < 5 or f[0].lower() not in ("hkcu", "hklm"):
                continue
            value_name, data = f[2], f[4]
            if value_name in ROLE_ORDER and "%" in data:
                add(value_name, data)

    # 2) [Scheme.Reg]：Schemes 值按固定 17 角色顺序逗号分隔
    if len(role_files) < 6:
        for lines in sections.values():
            for line in lines:
                f = [x.strip('"') for x in _split_fields(line.lstrip('"'))]
                if len(f) >= 5 and f[1].lower() == "control panel\\cursors\\schemes":
                    names = [x.strip() for x in subst(f[4]).split(",") if x.strip()]
                    for role, nm in zip(ROLE_ORDER, names):
                        add(role, nm)
                    break
            if len(role_files) >= 6:
                break

    # 3) [Strings] 直接映射
    for k, v in strings.items():
        role = STRING_KEY_TO_ROLE.get(k)
        if role and role not in role_files:
            add(role, v)

    if not scheme:
        # 从 Schemes 注册行里取 "%SCHEME_NAME%"
        for lines in sections.values():
            for line in lines:
                if "cursors\\schemes" in line.lower():
                    f = [x.strip('"') for x in _split_fields(line.lstrip('"'))]
                    if len(f) >= 3 and f[2] and not f[2].startswith("%"):
                        scheme = f[2]
                        break
    return scheme.strip(), role_files


# ----------------------------------------------------------------------
# .ani / .cur 解析
# ----------------------------------------------------------------------

def _cur_entries(blob: bytes) -> list[dict]:
    if len(blob) < 6:
        return []
    reserved, typ, count = struct.unpack_from("<HHH", blob, 0)
    out = []
    for k in range(count):
        off = 6 + k * 16
        if off + 16 > len(blob):
            break
        bw, bh, _cc, _rsv, hx, hy, size, img_off = struct.unpack_from("<BBBBHHII", blob, off)
        out.append({"w": bw or 256, "h": bh or 256, "hx": hx, "hy": hy, "size": size, "off": img_off})
    return out


def parse_ani(data: bytes) -> dict:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"ACON":
        raise ValueError("不是有效的 .ani 文件")
    pos, anih, frames = 12, None, []
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        sz = struct.unpack_from("<I", data, pos + 4)[0]
        body = data[pos + 8:pos + 8 + sz]
        if cid == b"anih" and len(body) >= 36:
            anih = struct.unpack_from("<9I", body, 0)
        elif cid == b"LIST" and body[:4] == b"fram":
            p = 4
            while p + 8 <= len(body):
                sid = body[p:p + 4]
                ssz = struct.unpack_from("<I", body, p + 4)[0]
                if sid == b"icon":
                    frames.append(body[p + 8:p + 8 + ssz])
                p += 8 + ssz + (ssz & 1)
        pos += 8 + sz + (sz & 1)
    if anih is None:
        raise ValueError(".ani 缺少 anih 头")
    rate = anih[7] or 5
    sizes = sorted({e["w"] for e in _cur_entries(frames[0])}) if frames else []
    return {
        "n_frames": anih[1],
        "n_steps": anih[2],
        "frame_ms": max(16, round(rate * 1000 / 60)),
        "frames": frames,
        "sizes": sizes,
    }


def _frame_to_image(blob: bytes, target: int = 72) -> Image.Image:
    return cursor_build.frame_to_image(blob, target)


def _preview_pngs(data: bytes, target: int = 72, max_frames: int = 24) -> list[bytes]:
    if data[:4] == b"RIFF" and data[8:12] == b"ACON":
        frames = parse_ani(data)["frames"][:max_frames]
    else:
        frames = [data]
    out = []
    for fr in frames:
        img = _frame_to_image(fr, target)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        out.append(buf.getvalue())
    return out


# ----------------------------------------------------------------------
# 主题包分析 / 安装
# ----------------------------------------------------------------------

def _match_member(members_by_base: dict[str, str], filename: str) -> str | None:
    low = filename.lower()
    if low in members_by_base:
        return members_by_base[low]
    stem = Path(low).stem
    for base, full in members_by_base.items():
        if Path(base).stem == stem:
            return full
    return None


def analyze_pack(zip_path: str | Path, want_preview: bool = True) -> dict:
    """只读分析 zip：返回方案名、角色→成员映射、尺寸/帧率信息、预览帧。不改动任何系统状态。

    want_preview=False 时不解码图像，用于快速检测扫描。"""
    zip_path = Path(zip_path)
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise PackError("不是有效的 zip 文件") from exc
    with zf:
        names = zf.namelist()
        cursor_names = [n for n in names if n.lower().endswith((".ani", ".cur")) and not n.endswith("/")]
        if not cursor_names:
            raise PackError("压缩包里没有 .cur / .ani 指针文件")
        members_by_base: dict[str, str] = {}
        for n in sorted(cursor_names, key=lambda s: (s.count("/"), len(s))):
            members_by_base.setdefault(Path(n).name.lower(), n)
        inf_names = [n for n in names if n.lower().endswith(".inf")]
        inf_names.sort(key=lambda s: (Path(s).name.lower() != "install.inf", s.count("/"), len(s)))

        warnings: list[str] = []
        scheme_name = ""
        role_map: dict[str, str] = {}
        inf_used = ""
        if inf_names:
            inf_used = inf_names[0]
            text = _decode(zf.read(inf_used))
            scheme_name, inf_roles = _parse_inf(text)
            for role, fn in inf_roles.items():
                member = _match_member(members_by_base, fn)
                if member:
                    role_map[role] = member
                else:
                    warnings.append(f"INF 里 {role} 指向的 {fn} 在包内找不到")
        else:
            warnings.append("包内没有 Install.inf，已按文件名猜测角色")

        # 文件名启发式补齐
        taken = set(role_map.values())
        for role, hints in _FILENAME_HINTS:
            if role in role_map:
                continue
            for base, full in members_by_base.items():
                if full in taken:
                    continue
                stem = Path(base).stem.lower()
                if any((stem == h if len(h) < 3 else h in stem) for h in hints):
                    role_map[role] = full
                    taken.add(full)
                    break

        if not scheme_name:
            scheme_name = re.sub(r"^[A-Za-z][_\-]\s*", "", zip_path.stem) or "Imported Cursors"

        ordered_roles = {r: role_map[r] for r in ROLE_ORDER if r in role_map}
        missing = [r for r in ROLE_ORDER if r not in ordered_roles]

        # 以 Arrow（或第一个可用角色）作为主信息源
        primary_role = "Arrow" if "Arrow" in ordered_roles else next(iter(ordered_roles), None)
        primary_data = zf.read(ordered_roles[primary_role]) if primary_role else b""

        meta = {"sizes": [], "frames": 0, "frame_ms": 0, "preview": []}
        if primary_data[:4] == b"RIFF" and primary_data[8:12] == b"ACON":
            try:
                info = parse_ani(primary_data)
                meta.update(sizes=info["sizes"], frames=info["n_frames"], frame_ms=info["frame_ms"])
                if want_preview:
                    meta["preview"] = _preview_pngs(primary_data)
            except Exception as exc:  # 单个动画损坏不应阻止安装
                warnings.append(f"动画解析失败：{exc}")
        elif primary_data[:4] == b"\x00\x00\x02\x00":
            try:
                meta["sizes"] = sorted({e["w"] for e in cursor_build.parse_icon_dir(primary_data)})
            except Exception:
                pass
        if want_preview and not meta["preview"]:
            try:
                meta["preview"] = _preview_pngs(primary_data)
            except Exception as exc:
                warnings.append(f"预览生成失败：{exc}")

        if missing:
            warnings.append("缺少角色：" + "、".join(missing))
        if not ordered_roles:
            raise PackError("未能从压缩包识别出任何指针角色")

        return {
            "zip_path": str(zip_path),
            "zip_name": zip_path.name,
            "scheme_name": scheme_name,
            "inf": inf_used,
            "roles": ordered_roles,
            "missing": missing,
            "warnings": warnings,
            "sizes": meta["sizes"],
            "frames": meta["frames"],
            "frame_ms": meta["frame_ms"],
            "preview": meta["preview"],
        }


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(s) < 3:
        s = "theme-" + hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
    return s[:48]


def list_themes(themes_root: str | Path) -> list[dict]:
    root = Path(themes_root)
    out: list[dict] = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        tj = d / "theme.json"
        if d.is_dir() and tj.exists():
            try:
                out.append(json.loads(tj.read_text(encoding="utf-8")))
            except Exception:
                continue
    out.sort(key=lambda t: (t.get("imported_at", ""), t.get("scheme_name", "")))
    return out


def load_theme(themes_root: str | Path, theme_id: str) -> dict | None:
    tj = Path(themes_root) / theme_id / "theme.json"
    if not tj.exists():
        return None
    return json.loads(tj.read_text(encoding="utf-8"))


def delete_theme(themes_root: str | Path, theme_id: str) -> None:
    d = Path(themes_root) / theme_id
    if d.exists() and (d / "theme.json").exists():
        shutil.rmtree(d, ignore_errors=True)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _store_pack(src: Path, packs_dir: Path) -> tuple[Path, str, str]:
    """把主题包移入统一主题包文件夹：复制 → 校验 SHA256 → 删除原件。

    返回 (统一文件夹内的实际路径, SHA256, 提示)。若源文件本来就在统一文件夹里则不复制；
    若统一文件夹中已有内容相同的包则直接复用（并删除源处的重复文件）。
    """
    packs_dir = Path(packs_dir)
    try:
        src_res = src.resolve()
        packs_res = packs_dir.resolve()
    except OSError as exc:
        raise PackError(f"无法解析主题包路径：{exc}") from exc
    if not src_res.is_file():
        raise PackError("主题包文件不存在")
    src_sha = _sha256_file(src_res)
    try:
        src_res.parent.relative_to(packs_res)
        in_packs = True
    except ValueError:
        in_packs = False
    if in_packs:
        return src_res, src_sha, ""

    packs_res.mkdir(parents=True, exist_ok=True)
    target = packs_res / src_res.name
    n = 2
    while target.exists():
        try:
            if _sha256_file(target) == src_sha:
                # 统一文件夹里已有完全相同的包：只需消费掉源处的这份重复文件
                note = ""
                try:
                    os.remove(src_res)
                except OSError as exc:
                    note = f"包已在主题包文件夹中，但原文件未能删除：{exc}"
                return target, src_sha, note
        except OSError:
            pass
        target = packs_res / f"{src_res.stem} ({n}){src_res.suffix}"
        n += 1

    tmp = packs_res / f".tmp-{os.getpid()}-{threading.get_ident()}-{src_res.name}"
    try:
        shutil.copy2(src_res, tmp)
        if _sha256_file(tmp) != src_sha:
            raise PackError("复制后的主题包校验不一致，已取消导入")
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    note = ""
    try:
        os.remove(src_res)
    except OSError as exc:
        note = f"已复制到主题包文件夹，但原文件未能删除：{exc}"
    return target, src_sha, note


def install_pack(zip_path: str | Path, themes_root: str | Path, packs_dir: str | Path) -> dict:
    """解析 zip 并把主题包移入统一的 packs_dir，主题库只保存包引用与预览。

    不写注册表、不改系统光标；zip 内文件按需读取，不把整套源文件解压进主题库。"""
    src = Path(zip_path)
    if not src.is_file():
        raise PackError("主题包文件不存在")
    if src.suffix.lower() != ".zip":
        raise PackError("只支持 .zip 主题包")
    try:
        info = analyze_pack(src)
    except PackError:
        raise
    except zipfile.BadZipFile as exc:
        raise PackError("不是有效的 zip 文件") from exc

    packs_dir = Path(packs_dir)
    target, digest, move_note = _store_pack(src, packs_dir)
    try:
        rel_pack = target.resolve().relative_to(packs_dir.resolve()).as_posix()
    except (ValueError, OSError):
        rel_pack = target.name

    root = Path(themes_root)
    root.mkdir(parents=True, exist_ok=True)
    scheme = info["scheme_name"]
    theme_id = None
    for existing in list_themes(root):
        if existing.get("scheme_name", "").lower() == scheme.lower():
            theme_id = existing["id"]
            break
    theme_id = theme_id or _slug(scheme)
    tdir = root / theme_id
    if tdir.exists():
        shutil.rmtree(tdir, ignore_errors=True)
    (tdir / "preview").mkdir(parents=True, exist_ok=True)

    preview_count = 0
    for i, png in enumerate(info["preview"]):
        (tdir / "preview" / f"{i:02d}.png").write_bytes(png)
        preview_count += 1

    warnings = list(info["warnings"])
    if move_note:
        warnings.append(move_note)
    theme = {
        "id": theme_id,
        "scheme_name": scheme,
        "kind": "zip",
        "source": str(src),
        "source_zip": src.name,
        "pack": rel_pack,
        "pack_sha256": digest,
        "pack_roles": info["roles"],
        "files": {},
        "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "roles": list(info["roles"].keys()),
        "missing": info["missing"],
        "sizes": info["sizes"],
        "frames": info["frames"],
        "frame_ms": info["frame_ms"],
        "preview_count": preview_count,
        "warnings": warnings,
    }
    (tdir / "theme.json").write_text(json.dumps(theme, ensure_ascii=False, indent=2), encoding="utf-8")
    return theme


# ----------------------------------------------------------------------
# 文件夹 / 已安装方案（非压缩）主题：检测信息与导入
# ----------------------------------------------------------------------

def inspect_role_files(role_src: dict[str, str | Path], want_preview: bool = False) -> dict:
    """解析 角色→文件路径 的基本信息（尺寸、帧数、帧率、可选预览帧）。"""
    meta = {"sizes": [], "frames": 0, "frame_ms": 0, "preview": [], "warnings": []}
    if not role_src:
        return meta
    primary_role = "Arrow" if "Arrow" in role_src else next(iter(role_src))
    p = Path(role_src[primary_role])
    try:
        data = p.read_bytes()
    except OSError as exc:
        meta["warnings"].append(f"读取主指针文件失败：{exc}")
        return meta
    if data[:4] == b"RIFF" and data[8:12] == b"ACON":
        try:
            info = parse_ani(data)
            meta.update(sizes=info["sizes"], frames=info["n_frames"], frame_ms=info["frame_ms"])
            if want_preview:
                meta["preview"] = _preview_pngs(data)
        except Exception as exc:
            meta["warnings"].append(f"动画解析失败：{exc}")
    elif data[:4] == b"\x00\x00\x02\x00":
        try:
            meta["sizes"] = sorted({e["w"] for e in cursor_build.parse_icon_dir(data)})
        except Exception:
            pass
        if want_preview:
            try:
                meta["preview"] = _preview_pngs(data)
            except Exception as exc:
                meta["warnings"].append(f"预览生成失败：{exc}")
    else:
        meta["warnings"].append("主指针文件不是有效的 .ani / .cur")
    return meta


def _existing_or_new_theme_id(root: Path, scheme: str) -> str:
    for existing in list_themes(root):
        if existing.get("scheme_name", "").lower() == scheme.lower():
            return existing["id"]
    return _slug(scheme)


def install_from_files(
    role_src: dict[str, str | Path],
    scheme_name: str,
    themes_root: str | Path,
    source: str = "",
    kind: str = "folder",
) -> dict:
    """把文件夹/系统已安装方案里的指针文件复制进主题库并生成预览。不改系统状态。"""
    ordered = {r: Path(role_src[r]) for r in ROLE_ORDER if r in role_src and Path(role_src[r]).is_file()}
    if not ordered:
        raise PackError("没有可导入的 .cur / .ani 文件")
    root = Path(themes_root)
    root.mkdir(parents=True, exist_ok=True)
    scheme = (scheme_name or "").strip() or "Detected Cursors"
    theme_id = _existing_or_new_theme_id(root, scheme)
    tdir = root / theme_id
    if tdir.exists():
        shutil.rmtree(tdir, ignore_errors=True)
    (tdir / "files").mkdir(parents=True, exist_ok=True)
    (tdir / "preview").mkdir(parents=True, exist_ok=True)

    files_rel: dict[str, str] = {}
    for role, src in ordered.items():
        ext = src.suffix.lower() or ".ani"
        rel = f"files/{role}{ext}"
        shutil.copyfile(src, tdir / rel)
        files_rel[role] = rel

    meta = inspect_role_files(ordered, want_preview=True)
    preview_count = 0
    for i, png in enumerate(meta["preview"]):
        (tdir / "preview" / f"{i:02d}.png").write_bytes(png)
        preview_count += 1

    missing = [r for r in ROLE_ORDER if r not in ordered]
    warnings = list(meta["warnings"])
    if missing:
        warnings.append("缺少角色：" + "、".join(missing))

    theme = {
        "id": theme_id,
        "scheme_name": scheme,
        "source_zip": "",
        "source": source,
        "kind": kind,
        "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "roles": list(ordered.keys()),
        "files": files_rel,
        "missing": missing,
        "sizes": meta["sizes"],
        "frames": meta["frames"],
        "frame_ms": meta["frame_ms"],
        "preview_count": preview_count,
        "warnings": warnings,
    }
    (tdir / "theme.json").write_text(json.dumps(theme, ensure_ascii=False, indent=2), encoding="utf-8")
    return theme
