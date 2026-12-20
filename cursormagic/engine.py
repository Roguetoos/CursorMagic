"""业务编排：配置、主题库、真实尺寸生成、应用/还原、隐藏指针、本机检测。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import winreg
from pathlib import Path

from . import cursor_build, detect, win32
from .theme_pack import delete_theme, install_pack, list_themes, load_theme

# Windows 辅助功能“指针大小”15 档对应的像素值：32 + 16*k
SIZE_STEPS = [32 + 16 * i for i in range(15)]
# 常见的原生内嵌尺寸档
NATIVE_SIZES = [32, 48, 64, 80, 96, 128, 256]


def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"))


def legacy_home() -> Path:
    """改名前的旧数据目录（CursorBox 时代）。"""
    return _local_appdata() / "CursorBox"


def default_home() -> Path:
    env = os.environ.get("CURSORMAGIC_HOME") or os.environ.get("CURSORBOX_HOME")
    if env:
        return Path(env)
    new = _local_appdata() / "CursorMagic"
    old = legacy_home()
    if not new.exists() and old.exists():
        # 首次以 CursorMagic 启动：把旧版 CursorBox 数据目录整体迁移过来
        try:
            shutil.move(str(old), str(new))
        except OSError:
            if old.exists():
                return old
    return new


def _documents_dir() -> Path:
    docs: Path | None = None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            raw = winreg.QueryValueEx(key, "Personal")[0]
        expanded = os.path.expandvars(str(raw))
        if expanded:
            docs = Path(expanded)
    except OSError:
        docs = None
    if docs is None:
        docs = Path.home() / "Documents"
    return docs


def legacy_packs_dir() -> Path:
    return _documents_dir() / "CursorBox" / "主题包"


def default_packs_dir() -> Path:
    """统一主题包文件夹：默认 文档\\CursorMagic\\主题包（跟随系统“文档”位置，如 OneDrive 重定向）。"""
    env = os.environ.get("CURSORMAGIC_PACKS_DIR") or os.environ.get("CURSORBOX_PACKS_DIR")
    if env:
        return Path(env)
    return _documents_dir() / "CursorMagic" / "主题包"


def migrate_legacy_packs_dir(docs_dir: str | Path | None = None) -> bool:
    """首次启动时，把旧的 文档\\CursorBox\\主题包 整体搬到 文档\\CursorMagic\\主题包。"""
    docs = Path(docs_dir) if docs_dir is not None else _documents_dir()
    old = docs / "CursorBox" / "主题包"
    new = docs / "CursorMagic" / "主题包"
    if new.exists() or not old.exists():
        return False
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(new))
        try:
            old.parent.rmdir()
        except OSError:
            pass
        return True
    except OSError:
        return False


DEFAULT_CONFIG = {
    "hotkey": "Ctrl+Alt+H",
    "quick_hotkey": "Ctrl+Alt+S",
    "quick_themes": None,
    "hide_timeout_ms": 10000,
    "move_threshold_px": 4,
    "baseline_cursors": None,
    "baseline_size_px": 32,
    "baseline_acc_cursor_size": None,
    "active_theme": None,
    "size_px": None,
    "scan_dirs": [],
    "cache_keep_sizes": 2,
    "packs_dir": "",
}


class CursorEngine:
    def __init__(self, home: str | Path | None = None, packs_dir: str | Path | None = None):
        self.home = Path(home) if home else default_home()
        self.themes_root = self.home / "themes"
        self.config_path = self.home / "config.json"
        self._packs_dir_override = Path(packs_dir).expanduser() if packs_dir else None
        self.home.mkdir(parents=True, exist_ok=True)
        self.themes_root.mkdir(parents=True, exist_ok=True)
        self.config = dict(DEFAULT_CONFIG)
        self.config.update(self._load_config())
        if not isinstance(self.config.get("scan_dirs"), list):
            self.config["scan_dirs"] = []
        # 仅真实默认启动时迁移旧版路径（测试 / 显式 --home、--packs-dir、环境变量覆盖不触碰真实目录）
        self.migrated_packs_dir = False
        env_override = any(os.environ.get(k) for k in (
            "CURSORMAGIC_HOME", "CURSORBOX_HOME", "CURSORMAGIC_PACKS_DIR", "CURSORBOX_PACKS_DIR",
        ))
        if home is None and packs_dir is None and not env_override:
            self.migrated_packs_dir = migrate_legacy_packs_dir()
            raw = str(self.config.get("packs_dir") or "").strip()
            if raw and Path(os.path.expandvars(raw)) == legacy_packs_dir():
                self.config["packs_dir"] = ""
                self.save_config()
        self.blank_cur = self.home / "blank.cur"
        self.hider = win32.CursorHider(
            self.blank_cur,
            timeout_ms=int(self.config.get("hide_timeout_ms", 10000)),
            move_threshold_px=int(self.config.get("move_threshold_px", 4)),
        )
        self.hider.on_restore = self._restore_after_hide

    # ---------------- 配置 ----------------
    def _load_config(self) -> dict:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_config(self) -> None:
        self.config_path.write_text(
            json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def ensure_baseline(self) -> None:
        """首次改动系统前，保存用户原本的指针设置，用于“还原初始指针”。"""
        if not self.config.get("baseline_cursors"):
            self.config["baseline_cursors"] = win32.snapshot_cursors_key()
            self.config["baseline_size_px"] = win32.get_cursor_base_size(32)
            try:
                self.config["baseline_acc_cursor_size"] = win32.get_acc_cursor_size_level()
            except Exception:
                self.config["baseline_acc_cursor_size"] = None
            self.save_config()

    # ---------------- 开机自启动（HKCU Run） ----------------
    def autostart_command(self) -> str:
        """登录时执行的命令：打包版直接运行 exe；源码/开发版用 pythonw 运行 main.py。
        均带 --minimized，登录后静默驻留托盘并自动按保存尺寸校准指针。"""
        if getattr(sys, "frozen", False):
            return f'"{Path(sys.executable)}" --minimized'
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        if pyw.exists():
            exe = pyw
        script = Path(__file__).resolve().parent.parent / "main.py"
        return f'"{exe}" "{script}" --minimized'

    def autostart_enabled(self) -> bool:
        try:
            return bool(win32.get_autostart_command())
        except OSError:
            return False

    def set_autostart(self, enabled: bool) -> tuple[bool, str]:
        try:
            if enabled:
                cmd = self.autostart_command()
                win32.set_autostart_command(cmd)
                return True, "已开启开机自启动：登录后自动在托盘运行并校准指针"
            win32.delete_autostart_command()
            return True, "已关闭开机自启动"
        except OSError as exc:
            return False, f"{'开启' if enabled else '关闭'}开机自启动失败：{exc}"

    # ---------------- 主题库 ----------------
    @property
    def packs_root(self) -> Path:
        """统一主题包文件夹；config["packs_dir"] 可覆盖默认的 文档\\CursorMagic\\主题包。"""
        if self._packs_dir_override is not None:
            return self._packs_dir_override
        raw = str(self.config.get("packs_dir") or "").strip()
        if raw:
            return Path(os.path.expandvars(os.path.expanduser(raw)))
        return default_packs_dir()

    def ensure_packs_dir(self) -> Path:
        d = self.packs_root
        d.mkdir(parents=True, exist_ok=True)
        return d

    def themes(self) -> list[dict]:
        return list_themes(self.themes_root)

    def theme(self, theme_id: str) -> dict | None:
        return load_theme(self.themes_root, theme_id)

    def theme_root(self, theme_id: str) -> Path:
        return self.themes_root / theme_id

    # ---------------- 快捷切换主题轮换 ----------------
    def quick_theme_ids(self) -> list[str]:
        """按主题库顺序返回参与快捷切换的主题 id；quick_themes=None 表示全部参与。"""
        ids = [t["id"] for t in self.themes()]
        raw = self.config.get("quick_themes")
        if raw is None:
            return ids
        wanted = set(raw) if isinstance(raw, list) else set()
        return [i for i in ids if i in wanted]

    def theme_in_quick(self, theme_id: str) -> bool:
        raw = self.config.get("quick_themes")
        if raw is None:
            return True
        return isinstance(raw, list) and theme_id in raw

    def set_quick_themes(self, ids: list[str]) -> None:
        """显式设置参与快捷切换的主题（保持传入顺序去重）；空列表表示都不参与。"""
        self.config["quick_themes"] = list(dict.fromkeys(str(i) for i in ids))
        self.save_config()

    def next_quick_theme(self) -> str | None:
        """返回下一次快捷切换应应用的主题 id；当前不在轮换列表时从第一套开始。"""
        ids = self.quick_theme_ids()
        if not ids:
            return None
        active = self.active_theme()
        if active in ids:
            return ids[(ids.index(active) + 1) % len(ids)]
        return ids[0]

    def install_zip(self, zip_path: str | Path) -> dict:
        """导入 zip 主题包：把原件移入统一主题包文件夹，再登记到主题库。"""
        return install_pack(zip_path, self.themes_root, self.packs_root)

    def import_candidate(self, cand: dict) -> dict:
        return detect.import_candidate(cand, self.themes_root, self.packs_root)

    def delete_theme(self, theme_id: str) -> tuple[bool, str]:
        th = self.theme(theme_id)
        if not th:
            return False, "主题不存在"
        if self.config.get("active_theme") == theme_id:
            ok, msg = self.restore_default()
            if not ok:
                return False, f"还原初始指针失败，未删除主题：{msg}"
        try:
            win32.delete_scheme_registration(th.get("scheme_name", ""))
        except OSError:
            pass
        delete_theme(self.themes_root, theme_id)
        raw = self.config.get("quick_themes")
        if isinstance(raw, list) and theme_id in raw:
            self.config["quick_themes"] = [i for i in raw if i != theme_id]
            self.save_config()
        note = ""
        if th.get("pack"):
            note = f"；主题包仍保留在主题包文件夹（{th['pack']}）"
        return True, f"已删除主题「{th.get('scheme_name', theme_id)}」{note}"

    # ---------------- 检测本机主题 ----------------
    def detect_local(self, extra_dirs: list[str | Path] | None = None,
                     include_default: bool = True, include_system: bool = True) -> list[dict]:
        return detect.scan_candidates(
            self.themes_root,
            extra_dirs=extra_dirs,
            include_system=include_system,
            include_default=include_default,
            scan_dirs=list(self.config.get("scan_dirs") or []),
            skip_root=self.home,
            packs_dir=self.packs_root,
        )

    def add_scan_dir(self, folder: str | Path) -> None:
        p = str(Path(folder))
        dirs = list(self.config.get("scan_dirs") or [])
        if p not in dirs:
            dirs.append(p)
            self.config["scan_dirs"] = dirs
            self.save_config()

    # ---------------- 状态 ----------------
    def current_size(self) -> int:
        px = win32.get_cursor_base_size(32)
        return max(16, min(256, px))

    def active_theme(self) -> str | None:
        tid = self.config.get("active_theme")
        if tid and self.theme(tid):
            return tid
        return None

    @staticmethod
    def size_quality(theme: dict | None, px: int) -> str:
        """native=原生档无损；resample=由更清的原生档缩小重采样；upscale=只有低清源，放大偏软。"""
        sizes = sorted({int(s) for s in ((theme or {}).get("sizes") or []) if s})
        if not sizes:
            return "resample"
        if px in sizes:
            return "native"
        if px < max(sizes):
            return "resample"
        return "upscale"

    # ---------------- 真实尺寸生成 ----------------
    def build_sized(self, theme_id: str, size_px: int) -> dict[str, str]:
        th = self.theme(theme_id)
        if not th:
            raise ValueError("主题不存在，请重新导入")
        px = max(16, min(256, int(size_px)))
        pack_path = (self.packs_root / th["pack"]) if th.get("pack") else None
        return cursor_build.build_sized_theme(
            self.theme_root(theme_id), th, px,
            keep=int(self.config.get("cache_keep_sizes", 2)),
            pack_path=pack_path,
        )

    def cached_paths(self, theme_id: str, size_px: int) -> dict[str, str] | None:
        return cursor_build.load_cached(self.theme_root(theme_id), int(size_px))

    def _role_paths(self, theme: dict, sized: dict[str, str]) -> tuple[dict[str, str], list[str]]:
        paths: dict[str, str] = {}
        missing: list[str] = []
        baseline = self.config.get("baseline_cursors") or {}
        for role in win32.ROLE_ORDER:
            p = sized.get(role)
            if p and Path(p).exists():
                paths[role] = p
                continue
            snap = baseline.get(role)
            if snap and snap[1]:
                bp = str(snap[1])
                if os.path.exists(os.path.expandvars(bp)):
                    paths[role] = bp
                    continue
            missing.append(role)
        return paths, missing

    # ---------------- 应用 ----------------
    def apply_prepared(self, theme_id: str, size_px: int, sized: dict[str, str]) -> tuple[bool, str]:
        """sized 已生成好：写注册表持久化，并立即把当前会话的 17 个系统光标换成原生尺寸位图。"""
        theme = self.theme(theme_id)
        if not theme:
            return False, "主题不存在，请重新导入"
        self.ensure_baseline()
        px = max(16, min(256, int(size_px)))
        paths, missing = self._role_paths(theme, sized)
        # 1) 注册表：方案、路径、基准尺寸（下次登录 / 锁屏回来时系统按它加载）
        try:
            win32.set_scheme_registration(
                theme["scheme_name"], [paths.get(r, "") for r in win32.ROLE_ORDER]
            )
            win32.set_active_cursors(theme["scheme_name"], paths, px)
        except OSError as exc:
            return False, f"写入指针设置失败：{exc}"
        # 2) 当前会话立即生效：
        #    Windows 绘制系统光标时会按 (基准尺寸/32) 放大位图；系统自身的刷新只会把文件缩回
        #    SM_CXCURSOR(通常 32px) 再拉伸，所以自定义大指针会变糊。这里把实时基准设回 32（倍率 1:1），
        #    再用 LoadImage(px, px) + SetSystemCursor 逐类换入原生 px 位图。
        live_ok = False
        try:
            win32.set_live_cursor_base_size(32)
            win32.set_acc_cursor_size_px(px)
            # 0x2029 会把 CursorBaseSize 写成 32，这里恢复成持久化的 px（仅写注册表，不触发重载）
            win32.set_cursor_base_size(px)
            live_ok = win32.apply_live_cursors(paths, px) > 0
        except Exception:
            live_ok = False
        if not live_ok:
            try:
                if not (win32.spi_set_cursors() or win32.reload_cursors_from_registry()):
                    return False, "系统拒绝刷新指针（SPI_SETCURSORS 失败）"
            except Exception as exc:
                return False, f"应用指针失败：{exc}"
        self.config["active_theme"] = theme_id
        self.config["size_px"] = px
        self.save_config()
        q = self.size_quality(theme, px)
        q_text = {"native": "原生高清", "resample": "高清重采样", "upscale": "低清源放大"}[q]
        note = f"已应用「{theme['scheme_name']}」 · {px} px · {q_text}"
        if missing:
            note += f"（{len(missing)} 个角色保持初始设置）"
        return True, note

    def restore_live_cursors(self) -> bool:
        """把当前启用主题按已保存的像素尺寸重新写入系统光标（恢复隐藏/系统重载之后调用）。"""
        tid = self.active_theme()
        px = int(self.config.get("size_px") or 0)
        if not tid or not px:
            return False
        th = self.theme(tid)
        if not th:
            return False
        sized = self.cached_paths(tid, px)
        if not sized:
            try:
                sized = self.build_sized(tid, px)
            except Exception:
                return False
        paths, _ = self._role_paths(th, sized)
        try:
            win32.set_live_cursor_base_size(32)
            win32.set_cursor_base_size(px)
            win32.set_acc_cursor_size_px(px)
            return win32.apply_live_cursors(paths, px) > 0
        except Exception:
            return False

    def _restore_after_hide(self) -> bool:
        """隐藏指针后的恢复：启用主题时按原生大尺寸重新换入，否则交回系统重载。"""
        if self.restore_live_cursors():
            return True
        return win32.spi_set_cursors() or win32.reload_cursors_from_registry()

    def apply_theme(self, theme_id: str, size_px: int | None = None) -> tuple[bool, str]:
        theme = self.theme(theme_id)
        if not theme:
            return False, "主题不存在，请重新导入"
        size = int(size_px or self.config.get("size_px") or self.current_size() or 48)
        size = max(16, min(256, size))
        try:
            sized = self.build_sized(theme_id, size)
        except Exception as exc:
            return False, f"生成 {size} px 指针失败：{exc}"
        return self.apply_prepared(theme_id, size, sized)

    def set_size(self, size_px: int) -> tuple[bool, str]:
        size = max(16, min(256, int(size_px)))
        active = self.active_theme()
        if active:
            return self.apply_theme(active, size)
        # 没有启用主题：调整的是系统自带指针档位
        self.ensure_baseline()
        try:
            if not win32.set_live_cursor_base_size(size):
                win32.set_cursor_base_size(size)
            win32.set_acc_cursor_size_px(size)
            if not win32.spi_set_cursors():
                return False, "系统拒绝刷新指针"
        except OSError as exc:
            return False, f"写入指针大小失败：{exc}"
        self.config["size_px"] = size
        self.save_config()
        return True, f"指针大小已设为 {size} px"

    def restore_default(self) -> tuple[bool, str]:
        baseline = self.config.get("baseline_cursors")
        if not baseline:
            return False, "还没有可还原的初始设置"
        base_px = int(self.config.get("baseline_size_px") or 32)
        try:
            win32.restore_cursors_key(baseline)
            acc = self.config.get("baseline_acc_cursor_size")
            if acc is not None:
                win32.set_acc_cursor_size_level(int(acc))
            if not win32.set_live_cursor_base_size(base_px):
                win32.set_cursor_base_size(base_px)
            if not (win32.spi_set_cursors() or win32.reload_cursors_from_registry()):
                return False, "还原失败：系统拒绝刷新指针"
        except OSError as exc:
            return False, f"还原失败：{exc}"
        self.config["active_theme"] = None
        self.config["size_px"] = self.config.get("baseline_size_px", 32)
        self.save_config()
        return True, "已还原为使用 CursorMagic 之前的指针设置"

    # ---------------- 隐藏指针 ----------------
    @property
    def is_hidden(self) -> bool:
        return self.hider.hidden

    def hide_cursor(self) -> tuple[bool, str]:
        ok, err = self.hider.hide()
        return ok, (err or "指针已隐藏 · 移动/点击/再按快捷键恢复")

    def restore_cursor(self) -> tuple[bool, str]:
        ok = self.hider.restore()
        return ok, ("指针已恢复" if ok else "恢复失败，请点击托盘菜单重试")

    def toggle_cursor(self) -> tuple[bool, str]:
        if self.hider.hidden:
            return self.restore_cursor()
        return self.hide_cursor()

    def poll_hider(self) -> str | None:
        """若满足自动恢复条件则恢复，返回恢复原因。由 UI 定时器在隐藏期间调用。"""
        reason = self.hider.should_restore()
        if reason:
            self.hider.restore()
        return reason
