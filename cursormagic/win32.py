"""Win32 底层封装：全局热键、系统光标隐藏/恢复、光标注册表读写。

全部为用户态公开 API（RegisterHotKey / SetSystemCursor / SystemParametersInfo / winreg），
不写驱动、不注入进程、不需要管理员权限。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import struct
import threading
import time
import winreg
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

HKCU = winreg.HKEY_CURRENT_USER
CURSORS_KEY = r"Control Panel\Cursors"
SCHEMES_KEY = r"Control Panel\Cursors\Schemes"

# 注册表里 17 个角色的值名，顺序与 Windows “指针”方案字符串一致
ROLE_ORDER = [
    "Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen",
    "No", "SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow",
    "Hand", "Pin", "Person",
]

# 17 个系统光标 ID（IDC_* / OCR_*）与 17 个角色的对应关系
# 注意：IDC_NO=32648、IDC_HAND=32649、IDC_APPSTARTING=32650、IDC_HELP=32651
ROLE_OCR = {
    "Arrow": 32512, "IBeam": 32513, "Wait": 32514, "Crosshair": 32515,
    "UpArrow": 32516, "NWPen": 32631, "SizeNWSE": 32642, "SizeNESW": 32643,
    "SizeWE": 32644, "SizeNS": 32645, "SizeAll": 32646, "No": 32648,
    "Hand": 32649, "AppStarting": 32650, "Help": 32651, "Pin": 32671,
    "Person": 32672,
}
OCR_IDS = list(ROLE_OCR.values())

SPI_SETCURSORS = 0x0057
SPI_GETCURSORSIZE = 0x2028   # 未公开：读取当前会话指针基准尺寸
SPI_SETCURSORSIZE = 0x2029   # 未公开：设置当前会话指针基准尺寸（pvParam = 像素值）
SPIF_UPDATEINIFILE = 0x0001
SPIF_SENDCHANGE = 0x0002
IMAGE_CURSOR = 2
LR_LOADFROMFILE = 0x0010
ACC_KEY = r"Software\Microsoft\Accessibility"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "CursorMagic"
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
WM_QUIT, WM_HOTKEY = 0x0012, 0x0312
HOTKEY_ID = 0xC0B0

# ---- 原型声明 ----
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostThreadMessageW.restype = wt.BOOL
user32.SetSystemCursor.argtypes = [wt.HANDLE, wt.DWORD]
user32.SetSystemCursor.restype = wt.BOOL
user32.CopyIcon.argtypes = [wt.HANDLE]
user32.CopyIcon.restype = wt.HANDLE
user32.DestroyCursor.argtypes = [wt.HANDLE]
user32.DestroyCursor.restype = wt.BOOL
user32.LoadCursorFromFileW.argtypes = [wt.LPCWSTR]
user32.LoadCursorFromFileW.restype = wt.HANDLE
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, wt.LPVOID, wt.UINT]
user32.SystemParametersInfoW.restype = wt.BOOL
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetCurrentThreadId.restype = wt.DWORD


# ======================================================================
# 注册表：光标快照 / 应用方案 / 读当前大小
# ======================================================================

def snapshot_cursors_key() -> dict:
    """读取 HKCU\\Control Panel\\Cursors 的全部值，保存为可 JSON 化的快照。"""
    out: dict[str, list] = {}
    with winreg.OpenKey(HKCU, CURSORS_KEY) as key:
        i = 0
        while True:
            try:
                name, val, typ = winreg.EnumValue(key, i)
            except OSError:
                break
            if typ == winreg.REG_DWORD:
                out[name] = [winreg.REG_DWORD, int(val)]
            else:
                out[name] = [typ, str(val)]
            i += 1
    return out


def restore_cursors_key(snapshot: dict) -> None:
    """把 HKCU\\Control Panel\\Cursors 恢复成快照内容（先清空当前值）。"""
    with winreg.OpenKey(HKCU, CURSORS_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ) as key:
        # 删除现有全部值
        while True:
            try:
                name, _, _ = winreg.EnumValue(key, 0)
            except OSError:
                break
            winreg.DeleteValue(key, name)
        for name, (typ, val) in snapshot.items():
            if typ == winreg.REG_DWORD:
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(val))
            elif typ == winreg.REG_EXPAND_SZ:
                winreg.SetValueEx(key, name, 0, winreg.REG_EXPAND_SZ, str(val))
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(val))


def get_cursor_base_size(default: int = 32) -> int:
    try:
        with winreg.OpenKey(HKCU, CURSORS_KEY) as key:
            val, _ = winreg.QueryValueEx(key, "CursorBaseSize")
            px = int(val)
            return px if 16 <= px <= 256 else default
    except OSError:
        return default


def set_scheme_registration(scheme_name: str, paths: list[str]) -> None:
    """在 Schemes 下登记 17 个路径（REG_EXPAND_SZ 字符串）。"""
    with winreg.CreateKeyEx(HKCU, SCHEMES_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, scheme_name, 0, winreg.REG_EXPAND_SZ, ",".join(paths))


def delete_scheme_registration(scheme_name: str) -> None:
    """删除 CursorMagic 登记过的方案项（若存在）。"""
    if not scheme_name:
        return
    try:
        with winreg.OpenKey(HKCU, SCHEMES_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, scheme_name)
    except OSError:
        pass


def set_active_cursors(scheme_name: str, role_paths: dict[str, str], size_px: int | None = None) -> None:
    """写入当前方案：默认值为方案名、17 个角色路径、Scheme Source=1，可选 CursorBaseSize。"""
    with winreg.OpenKey(HKCU, CURSORS_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if scheme_name:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, scheme_name)
        for role in ROLE_ORDER:
            if role in role_paths and role_paths[role]:
                winreg.SetValueEx(key, role, 0, winreg.REG_EXPAND_SZ, role_paths[role])
        winreg.SetValueEx(key, "Scheme Source", 0, winreg.REG_DWORD, 1)
        if size_px:
            winreg.SetValueEx(key, "CursorBaseSize", 0, winreg.REG_DWORD, int(size_px))


def set_cursor_base_size(size_px: int) -> None:
    with winreg.OpenKey(HKCU, CURSORS_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "CursorBaseSize", 0, winreg.REG_DWORD, int(size_px))


def set_live_cursor_base_size(size_px: int) -> bool:
    """更新当前会话的指针基准尺寸（SystemParametersInfo 0x2029，同时写入 CursorBaseSize）。

    说明：Windows 在绘制时会按“基准尺寸 / 32”放大系统光标；想让本工具生成的原生像素
    指针按 1:1 清晰显示，需要把实时基准设回 32，再用 SetSystemCursor 直接换入大尺寸位图。
    """
    try:
        ok = user32.SystemParametersInfoW(
            SPI_SETCURSORSIZE, 0, ctypes.c_void_p(int(size_px)), SPIF_UPDATEINIFILE
        )
        return bool(ok)
    except Exception:
        return False


def get_live_cursor_base_size() -> int | None:
    try:
        val = wt.UINT(0)
        if user32.SystemParametersInfoW(SPI_GETCURSORSIZE, 0, ctypes.byref(val), 0):
            return int(val.value)
    except Exception:
        pass
    return None


def get_acc_cursor_size_level() -> int | None:
    """读取设置 → 辅助功能 → 鼠标指针大小档位（1..15）；没有该值时返回 None。"""
    try:
        with winreg.OpenKey(HKCU, ACC_KEY) as key:
            val, _ = winreg.QueryValueEx(key, "CursorSize")
            return int(val)
    except OSError:
        return None


def set_acc_cursor_size_level(level: int) -> None:
    try:
        with winreg.OpenKey(HKCU, ACC_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "CursorSize", 0, winreg.REG_DWORD, max(1, min(15, int(level))))
    except OSError:
        pass


def acc_level_for_px(size_px: int) -> int:
    """像素 → 辅助功能档位（1 档 = 32 px，每档 +16）。"""
    return max(1, min(15, (int(size_px) - 32) // 16 + 1))


# ---------------- 开机自启动（HKCU Run，免管理员） ----------------

def get_autostart_command(name: str = AUTOSTART_NAME) -> str:
    """读取当前用户的 Run 启动项命令；未设置返回空字符串。"""
    try:
        with winreg.OpenKey(HKCU, RUN_KEY) as key:
            val, _ = winreg.QueryValueEx(key, name)
        return str(val)
    except OSError:
        return ""


def set_autostart_command(command: str, name: str = AUTOSTART_NAME) -> None:
    with winreg.CreateKeyEx(HKCU, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)


def delete_autostart_command(name: str = AUTOSTART_NAME) -> None:
    try:
        with winreg.OpenKey(HKCU, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def set_acc_cursor_size_px(size_px: int) -> None:
    set_acc_cursor_size_level(acc_level_for_px(size_px))


def load_cursor_image(path: str | Path, size_px: int) -> int:
    """用 LoadImage 以指定像素加载光标文件（保留动画；不会像 LoadCursorFromFile 那样缩回 32px）。"""
    try:
        h = user32.LoadImageW(
            None, str(path), IMAGE_CURSOR, int(size_px), int(size_px), LR_LOADFROMFILE
        )
        return int(h or 0)
    except Exception:
        return 0


def apply_live_cursors(role_paths: dict[str, str], size_px: int) -> int:
    """立即把 17 个系统光标替换成 size_px 的原生位图（SetSystemCursor 接管句柄）。

    需要当前实时基准尺寸为 32（倍率 1:1），否则系统会在显示时再按倍率缩放。
    返回成功替换的角色数量。
    """
    replaced = 0
    for role, oid in ROLE_OCR.items():
        raw = role_paths.get(role)
        if not raw:
            continue
        path = os.path.expandvars(str(raw))
        if not os.path.exists(path):
            continue
        try:
            h = load_cursor_image(path, size_px)
            if not h:
                continue
            if user32.SetSystemCursor(ctypes.c_void_p(h), oid):
                replaced += 1
            else:
                user32.DestroyCursor(ctypes.c_void_p(h))
        except Exception:
            continue
    return replaced


def spi_set_cursors() -> bool:
    """让系统重新从注册表加载当前指针方案（立即生效）。

    实测 Win11：带 SPIF_UPDATEINIFILE 会失败并返回错误 6，只传 SPIF_SENDCHANGE（或 0）才成功。
    注册表由调用方自己写入，不需要 SPIF_UPDATEINIFILE。
    """
    return bool(user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, SPIF_SENDCHANGE))


def reload_cursors_from_registry() -> bool:
    """兜底恢复：按注册表当前 17 个角色路径逐个 SetSystemCursor。"""
    import os as _os
    replaced = 0
    try:
        with winreg.OpenKey(HKCU, CURSORS_KEY) as key:
            for role, oid in ROLE_OCR.items():
                try:
                    raw, _ = winreg.QueryValueEx(key, role)
                except OSError:
                    continue
                path = _os.path.expandvars(str(raw))
                if not path or not _os.path.exists(path):
                    continue
                hcur = user32.LoadCursorFromFileW(path)
                if not hcur:
                    continue
                copy = user32.CopyIcon(hcur)
                if copy and user32.SetSystemCursor(copy, oid):
                    replaced += 1
                elif copy:
                    user32.DestroyCursor(copy)
    except OSError:
        return False
    return replaced > 0


# ======================================================================
# 透明光标（用于快捷键隐藏指针）
# ======================================================================

def build_blank_cursor_bytes(size: int = 32) -> bytes:
    """生成一个全透明的 32 位 .cur 文件内容（BMP 帧，兼容性最好）。"""
    w = h = size
    xor = bytes(w * h * 4)                      # BGRA 全 0（全透明黑）
    and_row = ((w + 15) // 16) * 2              # AND 掩码每行按 WORD 对齐
    and_mask = b"\xff" * (and_row * h)          # 1 = 保留屏幕内容（透明）
    header = struct.pack(
        "<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(xor) + len(and_mask), 0, 0, 0, 0
    )
    image = header + xor + and_mask
    icon_dir = struct.pack("<HHH", 0, 2, 1)
    entry = struct.pack(
        "<BBBBHHII", w if w < 256 else 0, h if h < 256 else 0, 0, 0, 0, 0, len(image), 22
    )
    return icon_dir + entry + image


def ensure_blank_cursor(path: Path) -> Path:
    path = Path(path)
    if not path.exists() or path.stat().st_size < 100:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(build_blank_cursor_bytes(32))
    return path


# ======================================================================
# 全局热键线程
# ======================================================================

_KEY_NAMES = {
    "SPACE": 0x20, "TAB": 0x09, "BACKSPACE": 0x08, "INS": 0x2D, "INSERT": 0x2D,
    "DEL": 0x2E, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23, "PGUP": 0x21,
    "PGDOWN": 0x22, "PAUSE": 0x13, "PRINT": 0x2C,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
}
_MOD_NAMES = {
    "CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL, "ALT": MOD_ALT, "SHIFT": MOD_SHIFT,
    "META": MOD_WIN, "WIN": MOD_WIN,
}


def parse_hotkey(combo: str) -> tuple[int, int]:
    """把 'Ctrl+Alt+H' 解析成 (modifiers, vk)。"""
    tokens = [t.strip().upper() for t in combo.replace(" ", "").split("+") if t.strip()]
    if len(tokens) < 2:
        raise ValueError("快捷键需要包含修饰键（Ctrl / Alt / Shift / Win）")
    mods = 0
    for t in tokens[:-1]:
        if t not in _MOD_NAMES:
            raise ValueError(f"不认识的修饰键：{t}")
        flag = _MOD_NAMES[t]
        if mods & flag:
            raise ValueError(f"修饰键重复：{t}")
        mods |= flag
    key = tokens[-1]
    if key in _KEY_NAMES:
        vk = _KEY_NAMES[key]
    elif len(key) == 1 and (key.isalnum()):
        vk = ord(key)
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"不支持的按键：{key}")
    if mods == 0:
        raise ValueError("快捷键至少需要一个修饰键（Ctrl / Alt / Shift / Win）")
    return mods, vk


class HotkeyThread(threading.Thread):
    """专用消息循环线程；空闲时阻塞在 GetMessage，零 CPU 占用。"""

    def __init__(self, combo: str, on_press):
        super().__init__(daemon=True, name="CursorMagicHotkey")
        self.combo = combo
        self.on_press = on_press
        self.ready = threading.Event()
        self.ok = False
        self.error = ""
        self.tid = 0

    def run(self) -> None:
        try:
            mods, vk = parse_hotkey(self.combo)
        except ValueError as exc:
            self.error = str(exc)
            self.ready.set()
            return
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # 创建线程消息队列
        self.tid = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            err = ctypes.get_last_error()
            self.error = f"热键注册失败（错误码 {err}），可能已被其他程序占用"
            self.ready.set()
            return
        self.ok = True
        self.ready.set()
        try:
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    try:
                        self.on_press()
                    except Exception:
                        pass
        finally:
            user32.UnregisterHotKey(None, HOTKEY_ID)

    def start_and_wait(self, timeout: float = 1.5) -> bool:
        self.start()
        self.ready.wait(timeout)
        return self.ok

    def stop(self) -> None:
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


# ======================================================================
# 隐藏 / 恢复系统光标
# ======================================================================

class CursorHider:
    """把 17 个系统光标临时换成透明光标；恢复时让系统从注册表重载已应用的方案。"""

    def __init__(self, blank_cur: Path, timeout_ms: int = 10000, move_threshold_px: int = 4,
                 grace_ms: int = 180):
        self.blank_cur = ensure_blank_cursor(blank_cur)
        self.timeout_ms = timeout_ms
        self.move_threshold_px = move_threshold_px
        self.grace_ms = grace_ms
        self.hidden = False
        self._t0 = 0.0
        self._pt = wt.POINT()
        self._need_release = False
        # 由业务层注入：隐藏后恢复时优先重新应用自定义大尺寸指针（返回是否成功）
        self.on_restore = None

    def hide(self) -> tuple[bool, str]:
        if self.hidden:
            return True, ""
        hcur = user32.LoadCursorFromFileW(str(self.blank_cur))
        if not hcur:
            return False, f"无法加载透明光标（错误码 {ctypes.get_last_error()}）"
        replaced = 0
        for oid in OCR_IDS:
            copy = user32.CopyIcon(hcur)
            if not copy:
                continue
            if user32.SetSystemCursor(copy, oid):
                replaced += 1
            else:
                user32.DestroyCursor(copy)
        if replaced == 0:
            return False, "系统拒绝了光标替换"
        user32.GetCursorPos(ctypes.byref(self._pt))
        self._t0 = time.monotonic()
        # 如果是用鼠标点按钮/托盘触发的隐藏，先等按键松开，避免立刻被当成“点击恢复”
        self._need_release = self._any_button_down()
        self.hidden = True
        return True, ""

    @staticmethod
    def _any_button_down() -> bool:
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04, 0x05, 0x06))

    def restore(self) -> bool:
        if not self.hidden:
            return True
        ok = False
        hook = self.on_restore
        if hook is not None:
            try:
                ok = bool(hook())
            except Exception:
                ok = False
        if not ok:
            ok = spi_set_cursors()
            if not ok:
                ok = reload_cursors_from_registry()
        self.hidden = False
        return ok

    def should_restore(self) -> str | None:
        """仅在隐藏状态下调用；返回恢复原因或 None。"""
        if not self.hidden:
            return None
        now = time.monotonic()
        elapsed = now - self._t0
        if elapsed * 1000 >= self.timeout_ms:
            return "timeout"
        down = self._any_button_down()
        if self._need_release:
            if not down:
                self._need_release = False
        elif down:
            return "click"
        if elapsed * 1000 >= self.grace_ms:
            pt = wt.POINT()
            if user32.GetCursorPos(ctypes.byref(pt)):
                dx = pt.x - self._pt.x
                dy = pt.y - self._pt.y
                if dx * dx + dy * dy > self.move_threshold_px ** 2:
                    return "move"
        return None


# ======================================================================
# 读取系统当前实际加载的指针位图尺寸（用于高 DPI 校准与验证）
# ======================================================================

class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
        ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP),
    ]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
        ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE),
        ("ptScreenPos", wt.POINT),
    ]


user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CURSORINFO)]
user32.GetCursorInfo.restype = wt.BOOL
user32.GetIconInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_ICONINFO)]
user32.GetIconInfo.restype = wt.BOOL
gdi32.GetObjectW.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wt.HANDLE]
gdi32.DeleteObject.restype = wt.BOOL


def measure_current_cursor() -> tuple[int, int] | None:
    """返回 Windows 当前正在显示的指针位图尺寸 (宽, 高)；读不到返回 None。"""
    try:
        ci = _CURSORINFO()
        ci.cbSize = ctypes.sizeof(_CURSORINFO)
        if not user32.GetCursorInfo(ctypes.byref(ci)) or not ci.hCursor:
            return None
        ii = _ICONINFO()
        if not user32.GetIconInfo(ci.hCursor, ctypes.byref(ii)):
            return None
        try:
            if ii.hbmColor:
                bm = _BITMAP()
                if gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(_BITMAP), ctypes.byref(bm)):
                    return int(bm.bmWidth), int(bm.bmHeight)
            if ii.hbmMask:
                bm = _BITMAP()
                if gdi32.GetObjectW(ii.hbmMask, ctypes.sizeof(_BITMAP), ctypes.byref(bm)):
                    return int(bm.bmWidth), int(bm.bmHeight) // 2
        finally:
            if ii.hbmColor:
                gdi32.DeleteObject(ii.hbmColor)
            if ii.hbmMask:
                gdi32.DeleteObject(ii.hbmMask)
    except Exception:
        return None
    return None
