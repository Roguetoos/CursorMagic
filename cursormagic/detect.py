"""本机指针主题检测：系统已安装方案、解压文件夹、散装 .cur/.ani、zip 压缩包。

安全约定：Install.inf 只作为文本读取解析，绝不执行；扫描只读，不修改任何文件。
"""
from __future__ import annotations

import os
import zipfile
import winreg
from pathlib import Path

from .theme_pack import (
    PackError,
    _FILENAME_HINTS,
    _decode,
    _match_member,
    _parse_inf,
    analyze_pack,
    inspect_role_files,
    install_from_files,
    install_pack,
    list_themes,
)
from .win32 import HKCU, ROLE_ORDER, SCHEMES_KEY

CUR_EXTS = (".cur", ".ani")
_SKIP_DIRS = {
    "node_modules", "__pycache__", ".git", ".svn", ".hg", ".idea", ".vscode",
    "$recycle.bin", "system volume information", "appdata", "application data",
    "windowsapps", "program files", "program files (x86)", "programdata",
}
_MAX_DEPTH = 4
_MAX_DIRS = 4000
_MAX_ZIPS = 80
_MAX_FOLDERS = 80


def default_scan_dirs() -> list[Path]:
    home = Path.home()
    dirs = [
        home / "Desktop", home / "Downloads", home / "Documents",
        home / "OneDrive" / "Desktop", home / "OneDrive" / "Downloads",
        home / "OneDrive" / "Documents",
    ]
    windir = os.environ.get("SystemRoot") or r"C:\Windows"
    dirs.append(Path(windir) / "Cursors")
    return [d for d in dirs if d.is_dir()]


def _is_under(path: Path, parent: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except Exception:
        return False


def installed_schemes() -> dict[str, list[str]]:
    """读取 HKCU\\Control Panel\\Cursors\\Schemes：方案名 → 17 个角色路径。"""
    out: dict[str, list[str]] = {}
    try:
        with winreg.OpenKey(HKCU, SCHEMES_KEY) as key:
            i = 0
            while True:
                try:
                    name, val, _typ = winreg.EnumValue(key, i)
                except OSError:
                    break
                parts = [p.strip().strip('"') for p in str(val).split(",")]
                if parts:
                    out[str(name)] = parts
                i += 1
    except OSError:
        pass
    return out


def _existing_names(themes_root: Path) -> set[str]:
    return {t.get("scheme_name", "").lower() for t in list_themes(themes_root)}


def _norm(path_like: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.expandvars(str(path_like))))
    except Exception:
        return str(path_like)


def _candidate(key: str, kind: str, name: str, source_label: str, path: str, role_src: dict[str, str],
               meta: dict | None, size_bytes: int, already: bool) -> dict:
    roles = list(role_src.keys())
    return {
        "key": key,
        "kind": kind,
        "name": name or "Detected Cursors",
        "source_label": source_label,
        "path": path,
        "role_src": role_src,
        "role_count": len(roles),
        "missing": [r for r in ROLE_ORDER if r not in role_src],
        "sizes": (meta or {}).get("sizes", []),
        "frames": (meta or {}).get("frames", 0),
        "frame_ms": (meta or {}).get("frame_ms", 0),
        "size_bytes": int(size_bytes),
        "already": already,
    }


# ----------------------------------------------------------------------
# 1) 系统已安装方案
# ----------------------------------------------------------------------

def scan_installed(themes_root: Path) -> tuple[list[dict], set[str]]:
    existing = _existing_names(themes_root)
    out: list[dict] = []
    scheme_dirs: set[str] = set()
    for name, parts in installed_schemes().items():
        role_src: dict[str, str] = {}
        for role, raw in zip(ROLE_ORDER, parts):
            p = os.path.expandvars(raw.strip().strip('"'))
            if not p or not p.lower().endswith(CUR_EXTS):
                continue
            if Path(p).is_file():
                role_src[role] = p
        if not role_src:
            continue
        paths = list(role_src.values())
        # 跳过 CursorMagic 自己登记的主题方案
        if all(_is_under(Path(p), themes_root) for p in paths):
            continue
        parents = {_norm(Path(p).parent) for p in paths}
        folder = Path(paths[0]).parent if len(parents) == 1 else Path(paths[0]).parent
        if len(parents) == 1:
            scheme_dirs.add(_norm(folder))
        meta = inspect_role_files(role_src, want_preview=False)
        out.append(_candidate(
            key="installed:" + name.lower(), kind="installed", name=name,
            source_label="系统已安装方案", path=str(folder), role_src=role_src,
            meta=meta, size_bytes=sum(Path(p).stat().st_size for p in paths if Path(p).is_file()),
            already=name.lower() in existing,
        ))
    return out, scheme_dirs


# ----------------------------------------------------------------------
# 2) 文件夹（解压后的主题 / 散装 cur、ani）
# ----------------------------------------------------------------------

def _cursor_files(d: Path) -> list[Path]:
    try:
        return sorted(
            (p for p in d.iterdir() if p.is_file() and p.suffix.lower() in CUR_EXTS),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return []


def inspect_folder(d: Path, scheme_dirs: set[str] | None = None, schemes: dict[str, list[str]] | None = None,
                   existing: set[str] | None = None) -> dict | None:
    files = _cursor_files(d)
    if not files:
        return None
    files_by_base = {f.name.lower(): f for f in files}
    mapping: dict[str, Path] = {}
    scheme = ""

    # 1) Install.inf（只读文本解析）
    infs = sorted((f for f in d.iterdir() if f.is_file() and f.suffix.lower() == ".inf"),
                  key=lambda f: (f.name.lower() != "install.inf", f.name.lower()))
    for inf in infs:
        try:
            text = _decode(inf.read_bytes())
            sname, inf_roles = _parse_inf(text)
            if sname and not scheme:
                scheme = sname
            for role, fn in inf_roles.items():
                hit = _match_member(files_by_base, fn)
                if hit:
                    mapping[role] = files_by_base[Path(hit).name.lower()]
            if mapping:
                break
        except Exception:
            continue

    # 2) 系统已安装方案里记录在这个文件夹上的精确映射
    if schemes:
        dnorm = _norm(d)
        for sname, parts in schemes.items():
            hits = [p for p in parts if os.path.expandvars(p).strip('"') and _norm(Path(os.path.expandvars(p).strip('"')).parent) == dnorm]
            if len(hits) >= 3:
                for role, raw in zip(ROLE_ORDER, parts):
                    fname = os.path.basename(os.path.expandvars(raw.strip().strip('"')))
                    f = files_by_base.get(fname.lower())
                    if f is not None:
                        mapping.setdefault(role, f)
                if not scheme:
                    scheme = sname
                break

    # 3) 文件名启发式补齐
    taken = {_norm(p) for p in mapping.values()}
    for role, hints in _FILENAME_HINTS:
        if role in mapping:
            continue
        for f in files:
            if _norm(f) in taken:
                continue
            stem = f.stem.lower()
            if any((stem == h if len(h) < 3 else h in stem) for h in hints):
                mapping[role] = f
                taken.add(_norm(f))
                break

    if not mapping:
        return None
    ordered = {r: str(mapping[r]) for r in ROLE_ORDER if r in mapping}
    meta = inspect_role_files(ordered, want_preview=False)
    key = "folder:" + _norm(d).lower()
    return _candidate(
        key=key, kind="folder", name=scheme or d.name,
        source_label="文件夹", path=str(d), role_src=ordered, meta=meta,
        size_bytes=sum(f.stat().st_size for f in files),
        already=(scheme or d.name).lower() in (existing or set()),
    )


def scan_folder_tree(root: Path, themes_root: Path, skip_root: Path | None = None,
                     scheme_dirs: set[str] | None = None) -> tuple[list[dict], list[Path]]:
    """在文件夹树中找解压主题目录和 zip 包（限深度与数量）。返回 (候选, zip路径)。"""
    root = Path(root)
    if not root.is_dir():
        return [], []
    windir = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    win_cursors = _norm(windir / "Cursors")
    schemes = installed_schemes()
    existing = _existing_names(themes_root)
    skip_resolved = [Path(themes_root)]
    if skip_root is not None:
        skip_resolved.append(Path(skip_root))

    folders: list[Path] = []
    zips: list[Path] = []
    seen_dirs = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack and seen_dirs < _MAX_DIRS and (len(folders) < _MAX_FOLDERS):
        d, depth = stack.pop()
        seen_dirs += 1
        if any(_is_under(d, s) for s in skip_resolved):
            continue
        low = d.name.lower()
        if d != root and (low.startswith(".") or low in _SKIP_DIRS or low.startswith("~$")):
            continue
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        # 当前目录里的 zip
        for e in entries:
            if len(zips) < _MAX_ZIPS and e.is_file() and e.suffix.lower() == ".zip" and not e.name.startswith("."):
                zips.append(e)
        cur_files = [e for e in entries if e.is_file() and e.suffix.lower() in CUR_EXTS]
        is_win_root = _norm(d) == win_cursors
        if cur_files and not is_win_root:
            if not any(_is_under(d, s) for s in skip_resolved):
                folders.append(d)
            continue  # 主题目录内部不再下钻
        if depth >= _MAX_DEPTH:
            continue
        for e in entries:
            if e.is_dir() and not e.is_symlink():
                low2 = e.name.lower()
                if low2.startswith(".") or low2 in _SKIP_DIRS or low2.startswith("~$"):
                    continue
                if any(_is_under(e, s) for s in skip_resolved):
                    continue
                stack.append((e, depth + 1))

    out: list[dict] = []
    for d in sorted(folders, key=lambda p: (len(p.parts), str(p).lower())):
        if scheme_dirs and _norm(d) in scheme_dirs:
            continue  # 已有“系统已安装方案”条目，避免重复
        try:
            c = inspect_folder(d, scheme_dirs=scheme_dirs, schemes=schemes, existing=existing)
        except Exception:
            c = None
        if c:
            out.append(c)
    return out, zips


def inspect_zip(zp: Path, themes_root: Path) -> dict | None:
    try:
        info = analyze_pack(zp, want_preview=False)
    except (PackError, zipfile.BadZipFile, OSError, Exception):
        return None
    roles = info.get("roles") or {}
    if not roles:
        return None
    try:
        size_bytes = zp.stat().st_size
    except OSError:
        size_bytes = 0
    existing = _existing_names(themes_root)
    return {
        "key": "zip:" + _norm(zp).lower(),
        "kind": "zip",
        "name": info["scheme_name"],
        "source_label": "ZIP 压缩包",
        "path": str(zp),
        "role_src": roles,
        "role_count": len(roles),
        "missing": info.get("missing", []),
        "sizes": info.get("sizes", []),
        "frames": info.get("frames", 0),
        "frame_ms": info.get("frame_ms", 0),
        "size_bytes": size_bytes,
        "already": info["scheme_name"].lower() in existing,
    }


# ----------------------------------------------------------------------
# 对外入口
# ----------------------------------------------------------------------

def scan_candidates(themes_root: str | Path, extra_dirs: list[str | Path] | None = None,
                    include_system: bool = True, include_default: bool = True,
                    scan_dirs: list[str] | None = None, skip_root: str | Path | None = None,
                    packs_dir: str | Path | None = None) -> list[dict]:
    themes_root = Path(themes_root)
    skip = Path(skip_root) if skip_root else themes_root.parent
    packs = Path(packs_dir) if packs_dir else None
    out: list[dict] = []
    scheme_dirs: set[str] = set()
    if include_system:
        installed, scheme_dirs = scan_installed(themes_root)
        out.extend(installed)

    roots: list[Path] = []
    seen_roots: set[str] = set()

    def add_root(p: str | Path) -> None:
        try:
            path = Path(p)
            if not path.is_dir():
                return
            key = _norm(path).lower()
            if key in seen_roots:
                return
            seen_roots.add(key)
            roots.append(path)
        except Exception:
            pass

    if include_default:
        for d in default_scan_dirs():
            add_root(d)
    for d in (scan_dirs or []):
        add_root(d)
    for d in (extra_dirs or []):
        add_root(d)

    found_zips: list[Path] = []
    for root in roots:
        if _is_under(root, themes_root):
            continue
        # 统一主题包文件夹本身若在数据目录内（自定义/测试），也允许被显式扫描
        root_skip = None if (packs is not None and _is_under(root, packs)) else skip
        folders, zips = scan_folder_tree(root, themes_root, skip_root=root_skip, scheme_dirs=scheme_dirs)
        out.extend(folders)
        for z in zips:
            if all(_norm(z) != _norm(x) for x in found_zips):
                found_zips.append(z)
    seen_names: set[str] = set()
    for c in out:
        seen_names.add(c["key"])
    for zp in sorted(found_zips, key=lambda p: str(p).lower()):
        c = inspect_zip(zp, themes_root)
        if c and c["key"] not in seen_names:
            seen_names.add(c["key"])
            out.append(c)

    # 去重（同 key）、限制数量
    dedup: list[dict] = []
    keys: set[str] = set()
    for c in out:
        if c["key"] in keys:
            continue
        keys.add(c["key"])
        dedup.append(c)
    return dedup[: _MAX_FOLDERS + _MAX_ZIPS + 40]


def import_candidate(cand: dict, themes_root: str | Path, packs_dir: str | Path) -> dict:
    """把一个检测候选导入主题库（复制文件 + 生成预览；不应用、不改系统）。

    zip 候选会移入统一主题包文件夹；文件夹/已安装方案候选复制进主题目录。"""
    if cand.get("kind") == "zip":
        return install_pack(cand["path"], themes_root, packs_dir)
    role_src = {r: p for r, p in (cand.get("role_src") or {}).items() if Path(p).is_file()}
    if not role_src:
        raise PackError("源文件已不存在，无法导入")
    return install_from_files(
        role_src, cand.get("name") or "Detected Cursors", themes_root,
        source=str(cand.get("path") or ""), kind=str(cand.get("kind") or "folder"),
    )
