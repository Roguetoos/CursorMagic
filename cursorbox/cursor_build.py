"""按目标像素生成单尺寸指针文件（.ani / .cur）。

原理：
- 主题的 .ani 每帧内嵌了多个尺寸的 PNG/DIB 条目；Windows 会从内嵌尺寸里挑一个显示，
  并不按注册表 CursorBaseSize 缩放第三方指针。
- 因此要真正改变大小，必须给系统一份“只含目标像素”的指针文件：
  * 目标尺寸是内嵌原生档 → 直接取该条目原图，无损重组；
  * 其他尺寸 → 取最接近的更大原生档，LANCZOS 重采样到精确目标像素；
  * 热点（hotspot）按比例缩放；帧数、帧率、动画序列保持不变。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import struct
import threading
import time
import zipfile
from pathlib import Path

from PIL import Image

PNG_SIG = b"\x89PNG\r\n\x1a\n"


# ----------------------------------------------------------------------
# ICONDIR / CUR 解析与封装
# ----------------------------------------------------------------------

def parse_icon_dir(blob: bytes) -> list[dict]:
    """解析 CUR/ICO 目录（type 2 = CUR，热点在 wPlane/wBitCount 字段）。"""
    if len(blob) < 6:
        return []
    reserved, typ, count = struct.unpack_from("<HHH", blob, 0)
    if reserved != 0 or typ != 2 or count == 0:
        return []
    out: list[dict] = []
    for k in range(count):
        off = 6 + k * 16
        if off + 16 > len(blob):
            break
        bw, bh, _cc, _rsv, hx, hy, size, img_off = struct.unpack_from("<BBBBHHII", blob, off)
        if img_off + size > len(blob):
            continue
        out.append({
            "w": bw or 256, "h": bh or 256, "hx": hx, "hy": hy,
            "size": size, "off": img_off, "raw": blob[img_off:img_off + size],
        })
    return out


def wrap_single_entry(raw: bytes, w: int, h: int, hx: int, hy: int) -> bytes:
    """把单张图像数据封装成只有一个条目的 .cur 文件内容。"""
    d = struct.pack("<HHH", 0, 2, 1)
    ent = struct.pack(
        "<BBBBHHII",
        w if w < 256 else 0, h if h < 256 else 0, 0, 0,
        max(0, min(255, int(hx))), max(0, min(255, int(hy))), len(raw), 22,
    )
    return d + ent + raw


# ----------------------------------------------------------------------
# 帧解码（PNG / DIB，支持 1/4/8/24/32 bpp 与 AND 掩码透明）
# ----------------------------------------------------------------------

def _decode_dib_cursor(raw: bytes) -> Image.Image:
    if len(raw) < 40:
        raise ValueError("DIB 数据过短")
    hdr_size = struct.unpack_from("<I", raw, 0)[0]
    w, h2, _planes, bpp, compression = struct.unpack_from("<iiHHI", raw, 4)
    h = abs(h2) // 2
    if w <= 0 or h <= 0:
        raise ValueError("DIB 尺寸无效")
    off = hdr_size
    masks = None
    if compression == 3:  # BI_BITFIELDS
        if hdr_size == 40:
            masks = struct.unpack_from("<III", raw, 40)
            off = 52
        else:
            masks = struct.unpack_from("<III", raw, 40)
    elif compression != 0:
        raise ValueError(f"不支持的 DIB 压缩方式 {compression}")

    palette: list[tuple[int, int, int, int]] = []
    if bpp <= 8:
        count = 1 << bpp
        palette = []
        for i in range(count):
            b, g, r, a = raw[off + i * 4: off + i * 4 + 4]
            palette.append((r, g, b, a if a else 255))
        off += count * 4

    xor_stride = ((w * bpp + 31) // 32) * 4
    and_stride = ((w + 31) // 32) * 4
    xor_off = off
    and_off = xor_off + xor_stride * h
    if and_off + and_stride * h > len(raw):
        # 有些文件省略 AND 掩码：按全不透明处理
        and_off = None

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    all_alpha_zero = bpp == 32

    for row in range(h):
        # DIB 行自下而上
        y = h - 1 - row
        xbase = xor_off + row * xor_stride
        abase = (and_off + row * and_stride) if and_off is not None else None
        for x in range(w):
            if bpp == 32:
                b, g, r, a = raw[xbase + x * 4: xbase + x * 4 + 4]
                if a:
                    all_alpha_zero = False
                if abase is not None:
                    and_bit = (raw[abase + (x >> 3)] >> (7 - (x & 7))) & 1
                else:
                    and_bit = 0
                if and_bit:
                    a = 0
                px[x, y] = (r, g, b, a)
            elif bpp == 24:
                b, g, r = raw[xbase + x * 3: xbase + x * 3 + 3]
                a = 0 if _and_bit(raw, abase, x) else 255
                px[x, y] = (r, g, b, a)
            else:
                if bpp == 8:
                    idx = raw[xbase + x]
                elif bpp == 4:
                    byte = raw[xbase + (x >> 1)]
                    idx = (byte >> 4) if (x & 1) == 0 else (byte & 0x0F)
                elif bpp == 1:
                    byte = raw[xbase + (x >> 3)]
                    idx = (byte >> (7 - (x & 7))) & 1
                else:
                    raise ValueError(f"不支持的 DIB 位深 {bpp}")
                r, g, b, pa = palette[idx] if idx < len(palette) else (0, 0, 0, 255)
                a = 0 if _and_bit(raw, abase, x) else 255
                if pa == 0:
                    a = 0
                px[x, y] = (r, g, b, a)

    if bpp == 32 and all_alpha_zero:
        # 32 位图但 alpha 全 0：以 AND 掩码为准
        for row in range(h):
            y = h - 1 - row
            xbase = xor_off + row * xor_stride
            abase = (and_off + row * and_stride) if and_off is not None else None
            for x in range(w):
                b, g, r, _a = raw[xbase + x * 4: xbase + x * 4 + 4]
                a = 0 if _and_bit(raw, abase, x) else 255
                px[x, y] = (r, g, b, a)
    return img


def _and_bit(raw: bytes, abase: int | None, x: int) -> int:
    if abase is None:
        return 0
    return (raw[abase + (x >> 3)] >> (7 - (x & 7))) & 1


def decode_entry(entry: dict) -> Image.Image:
    raw = entry["raw"]
    if raw[:8] == PNG_SIG:
        im = Image.open(io.BytesIO(raw))
        im.load()
        return im.convert("RGBA")
    # DIB：去掉可能存在的 BITMAPFILEHEADER 后自行解码，避免 Pillow 丢失 AND 掩码透明
    if raw[:2] == b"BM":
        data_off = struct.unpack_from("<I", raw, 10)[0]
        raw = raw[data_off:]
    return _decode_dib_cursor(raw)


def frame_to_image(blob: bytes, target: int, pick: str = "largest") -> Image.Image:
    """把一个 CUR 帧 blob 解码并缩放到 target×target（用于预览）。"""
    entries = parse_icon_dir(blob)
    if not entries:
        raise ValueError("不是有效的 CUR 帧")
    if pick == "largest":
        e = max(entries, key=lambda x: x["w"])
    else:
        e = min(entries, key=lambda x: x["w"])
    im = decode_entry(e)
    if im.size != (target, target):
        im = im.resize((target, target), Image.Resampling.LANCZOS)
    return im


def _encode_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=4)
    return buf.getvalue()


# ----------------------------------------------------------------------
# 单帧 / 整文件生成
# ----------------------------------------------------------------------

def resize_frame_blob(blob: bytes, target: int) -> bytes:
    """把一帧（CUR 文件结构，可能内嵌多尺寸）转成只含 target px 的单条目 CUR 帧。"""
    entries = parse_icon_dir(blob)
    if not entries:
        raise ValueError("ANIM/CUR 帧格式无法识别（缺少 CUR 目录头）")
    exact = next((e for e in entries if e["w"] == target and e["h"] == target), None)
    if exact is not None:
        # 原生档：原图 + 原热点直接复用，无损
        return wrap_single_entry(exact["raw"], target, target, exact["hx"], exact["hy"])
    bigger = [e for e in entries if e["w"] >= target]
    donor = min(bigger, key=lambda e: e["w"]) if bigger else max(entries, key=lambda e: e["w"])
    img = decode_entry(donor)
    if img.size != (target, target):
        img = img.resize((target, target), Image.Resampling.LANCZOS)
    hx = int(round(donor["hx"] * target / donor["w"]))
    hy = int(round(donor["hy"] * target / donor["h"]))
    hx = max(0, min(target - 1, hx))
    hy = max(0, min(target - 1, hy))
    return wrap_single_entry(_encode_png(img), target, target, hx, hy)


def _riff_chunks(data: bytes, start: int, end: int) -> list[tuple[bytes, bytes]]:
    out: list[tuple[bytes, bytes]] = []
    pos = start
    while pos + 8 <= end:
        cid = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        body_end = pos + 8 + size
        if body_end > end:
            break
        out.append((cid, data[pos + 8:body_end]))
        pos = body_end + (size & 1)
    return out


def _chunk(cid: bytes, body: bytes) -> bytes:
    out = cid + struct.pack("<I", len(body)) + body
    if len(body) & 1:
        out += b"\x00"
    return out


def rebuild_ani(data: bytes, target: int) -> bytes:
    """重建 .ani 容器：保留所有头部/时序/序列块，只替换帧目录里的每一帧。"""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"ACON":
        raise ValueError("不是有效的 .ani 文件")
    chunks = _riff_chunks(data, 12, len(data))
    new_chunks: list[bytes] = []
    replaced = 0
    for cid, body in chunks:
        if cid == b"LIST" and body[:4] == b"fram":
            children = _riff_chunks(body, 4, len(body))
            new_children: list[bytes] = []
            for sid, sbody in children:
                if sid == b"icon":
                    new_children.append(_chunk(b"icon", resize_frame_blob(sbody, target)))
                    replaced += 1
                else:
                    new_children.append(_chunk(sid, sbody))
            new_chunks.append(_chunk(b"LIST", b"fram" + b"".join(new_children)))
        else:
            new_chunks.append(_chunk(cid, body))
    if replaced == 0:
        raise ValueError(".ani 中没有找到帧数据")
    payload = b"ACON" + b"".join(new_chunks)
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def rebuild_cur(data: bytes, target: int) -> bytes:
    """重建 .cur 文件：生成只含 target px 的单条目文件。"""
    return resize_frame_blob(data, target)


# ----------------------------------------------------------------------
# 主题级缓存目录
# ----------------------------------------------------------------------

def sized_dir(theme_root: Path, px: int) -> Path:
    return Path(theme_root) / "sized" / str(int(px))


def cache_valid(theme_root: Path, px: int) -> bool:
    d = sized_dir(theme_root, px)
    mf = d / "manifest.json"
    if not mf.exists():
        return False
    try:
        info = json.loads(mf.read_text(encoding="utf-8"))
        files = info.get("files") or {}
        return bool(files) and all((d / rel).exists() for rel in files.values())
    except Exception:
        return False


def load_cached(theme_root: Path, px: int) -> dict[str, str] | None:
    d = sized_dir(theme_root, px)
    mf = d / "manifest.json"
    if not mf.exists():
        return None
    try:
        info = json.loads(mf.read_text(encoding="utf-8"))
        files = info.get("files") or {}
        if files and all((d / rel).exists() for rel in files.values()):
            return {role: str(d / rel) for role, rel in files.items()}
    except Exception:
        pass
    return None


def _prune_cache(sized_root: Path, keep_px: int, keep: int = 2) -> None:
    """只保留最近使用的 keep 个尺寸缓存（当前档必须保留），控制磁盘占用。"""
    if not sized_root.exists():
        return
    items = []
    for d in sized_root.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        try:
            items.append((d.stat().st_mtime, d.name))
        except OSError:
            continue
    items.sort(reverse=True)
    kept = 0
    for _mt, name in items:
        if name == str(keep_px):
            kept += 1
            continue
        if kept < max(1, keep):
            kept += 1
            continue
        try:
            shutil.rmtree(sized_root / name, ignore_errors=True)
        except OSError:
            pass
    # 清理遗留临时目录
    for d in sized_root.iterdir():
        if d.is_dir() and d.name.startswith(".tmp-"):
            try:
                if time.time() - d.stat().st_mtime > 60:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


_build_lock = threading.Lock()


def _rebuild_role_data(data: bytes, target: int) -> tuple[bytes, str] | None:
    """把一个角色文件按 target px 重建，返回 (数据, 扩展名)；非指针文件返回 None。"""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"ACON":
        return rebuild_ani(data, target), ".ani"
    if data[:4] == b"\x00\x00\x02\x00":
        return rebuild_cur(data, target), ".cur"
    return None


def build_sized_theme(
    theme_root: str | Path,
    theme: dict,
    px: int,
    keep: int = 2,
    pack_path: str | Path | None = None,
) -> dict[str, str]:
    """生成（或读取缓存）主题在 px 像素下的 17 类指针文件，返回 角色→文件路径。

    主题包主题（theme["pack"]）直接按需从统一主题包 zip 里读取角色文件，不在主题库常驻解压源；
    文件夹/已安装方案主题（theme["files"]）沿用主题目录里的复制文件。"""
    theme_root = Path(theme_root)
    px = int(px)
    if not 16 <= px <= 256:
        raise ValueError(f"不支持的指针尺寸 {px} px")
    cached = load_cached(theme_root, px)
    if cached:
        # 更新 mtime，LRU 时优先保留
        try:
            os.utime(sized_dir(theme_root, px), None)
        except OSError:
            pass
        return cached

    with _build_lock:
        cached = load_cached(theme_root, px)
        if cached:
            return cached
        sized_root = theme_root / "sized"
        sized_root.mkdir(parents=True, exist_ok=True)
        tmp = sized_root / f".tmp-{px}-{os.getpid()}-{threading.get_ident()}"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        files: dict[str, str] = {}
        try:
            if theme.get("pack"):
                pack_roles = theme.get("pack_roles") or {}
                if not pack_path:
                    raise FileNotFoundError(f"缺少主题包路径：{theme.get('pack')}")
                pack_path = Path(pack_path)
                if not pack_path.is_file():
                    raise FileNotFoundError(
                        f"主题包文件缺失：{pack_path}（请把主题包放回主题包文件夹，或重新导入）"
                    )
                with zipfile.ZipFile(pack_path) as zf:
                    for role, member in pack_roles.items():
                        try:
                            data = zf.read(member)
                        except KeyError:
                            continue
                        built = _rebuild_role_data(data, px)
                        if built is None:
                            continue
                        out, out_ext = built
                        name = f"{role}{out_ext}"
                        (tmp / name).write_bytes(out)
                        files[role] = name
            else:
                for role, rel in (theme.get("files") or {}).items():
                    src = theme_root / rel
                    if not src.exists():
                        continue
                    built = _rebuild_role_data(src.read_bytes(), px)
                    if built is None:
                        continue
                    out, out_ext = built
                    name = f"{role}{out_ext}"
                    (tmp / name).write_bytes(out)
                    files[role] = name
            if not files:
                raise ValueError("主题里没有可生成的 .ani/.cur 文件")
            (tmp / "manifest.json").write_text(
                json.dumps({"px": px, "files": files, "built_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                           ensure_ascii=False),
                encoding="utf-8",
            )
            target = sized_dir(theme_root, px)
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            os.replace(tmp, target)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        _prune_cache(sized_root, keep_px=px, keep=keep)
        return {role: str(sized_dir(theme_root, px) / name) for role, name in files.items()}
