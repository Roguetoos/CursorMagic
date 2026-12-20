"""CursorMagic 离屏界面流程测试（mock 系统调用，不会改真实指针/注册表）。

运行：.venv\\Scripts\\python.exe tests\\test_offscreen.py
"""
from __future__ import annotations

import os
import shutil
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cursormagic.win32 as w  # noqa: E402
from cursormagic import cursor_build  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

# 合成测试主题用的角色文件名（按 theme_pack 的文件名启发式可全部识别）
ROLE_FILES = {
    "Arrow": "arrow.ani", "Help": "help.ani", "AppStarting": "working.ani",
    "Wait": "busy.ani", "Crosshair": "crosshair.ani", "IBeam": "ibeam.ani",
    "NWPen": "nwpen.ani", "No": "no.ani", "SizeNS": "sizens.ani",
    "SizeWE": "sizewe.ani", "SizeNWSE": "sizenwse.ani", "SizeNESW": "sizenesw.ani",
    "SizeAll": "sizeall.ani", "UpArrow": "uparrow.ani", "Hand": "hand.ani",
    "Pin": "pin.ani", "Person": "person.ani",
}

_ARROW_PTS = [
    (0.10, 0.05), (0.10, 0.75), (0.30, 0.58), (0.45, 0.90),
    (0.60, 0.82), (0.45, 0.50), (0.72, 0.50),
]


def _make_cur_blob(sizes: list[int]) -> bytes:
    """内嵌多档尺寸 PNG 的 CUR 帧（合成箭头图）。"""
    entries = []
    for s in sizes:
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.polygon([(x * s, y * s) for x, y in _ARROW_PTS],
                  fill=(99, 197, 201, 255), outline=(14, 79, 76, 255))
        entries.append((s, max(0, int(s * 0.10)), max(0, int(s * 0.05)),
                        cursor_build._encode_png(img)))
    header = struct.pack("<HHH", 0, 2, len(entries))
    offset = 6 + 16 * len(entries)
    dirs, body = b"", b""
    for s, hx, hy, png in entries:
        dirs += struct.pack("<BBBBHHII", s if s < 256 else 0, s if s < 256 else 0,
                            0, 0, hx, hy, len(png), offset)
        body += png
        offset += len(png)
    return header + dirs + body


def _make_ani(sizes: list[int], frames: int = 2, rate: int = 5) -> bytes:
    blob = _make_cur_blob(sizes)
    anih = struct.pack("<9I", 36, frames, frames, 0, 0, 0, 0, rate, 1)
    fram = b"fram" + b"".join(cursor_build._chunk(b"icon", blob) for _ in range(frames))
    payload = b"ACON" + cursor_build._chunk(b"anih", anih) + cursor_build._chunk(b"LIST", fram)
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def _write_theme_dir(out_dir: Path, sizes: list[int], frames: int = 2) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = _make_ani(sizes, frames=frames)
    files = {}
    for role, fn in ROLE_FILES.items():
        p = out_dir / fn
        p.write_bytes(data)
        files[role] = str(p)
    return files


def _make_test_zips(zips_dir: Path, fixtures_root: Path) -> list[Path]:
    specs = {
        "Shu Animated A": [32, 48, 64, 96, 128, 256],
        "Shu Animated B": [32, 48, 64, 96, 128, 256],
        "Shu Animated C": [32, 48, 64, 80, 96, 128, 256],
        "Shu Animated D": [32, 48, 64, 96, 128, 192, 256],
        "Shu Animated E": [32, 48, 64, 96, 128, 256],
    }
    zips_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for name, sizes in specs.items():
        files = _write_theme_dir(fixtures_root / name, sizes)
        zp = zips_dir / f"{name}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            for role, path in files.items():
                zf.write(path, arcname=Path(path).name)
        out.append(zp)
    return sorted(out)

CALLS: list[tuple] = []
STATE = {"size": 48, "autostart": ""}


def install_mocks() -> None:
    w.snapshot_cursors_key = lambda: {
        r: [2, rf"C:\base\{r}.ani"] for r in w.ROLE_ORDER
    } | {"CursorBaseSize": [4, 48]}
    w.get_cursor_base_size = lambda default=32: STATE["size"]
    w.set_scheme_registration = lambda n, paths: CALLS.append(
        ("scheme", n, sum(1 for p in paths if p))
    )

    def set_active(n, paths, size=None):
        STATE["size"] = size or STATE["size"]
        CALLS.append(("active", n, size, len(paths), [str(p) for p in list(paths.values())]))

    def set_base(px):
        STATE["size"] = px
        CALLS.append(("basesize", px))

    def restore(snap):
        STATE["size"] = snap["CursorBaseSize"][1]
        CALLS.append(("restore",))

    w.set_active_cursors = set_active
    w.set_cursor_base_size = set_base
    w.spi_set_cursors = lambda: True
    w.reload_cursors_from_registry = lambda: True
    w.restore_cursors_key = restore
    w.delete_scheme_registration = lambda n: CALLS.append(("del_scheme", n))
    w.get_acc_cursor_size_level = lambda: 2
    w.set_acc_cursor_size_level = lambda lv: CALLS.append(("acc_level", lv))
    w.set_acc_cursor_size_px = lambda px: CALLS.append(("acc_px", px))
    w.set_live_cursor_base_size = lambda px: (CALLS.append(("live_base", px)) or True)

    def apply_live(paths, px):
        n = sum(1 for p in paths.values() if p)
        CALLS.append(("live_cursors", px, n))
        return n

    w.apply_live_cursors = apply_live
    w.get_autostart_command = lambda name="CursorMagic": STATE["autostart"]
    w.set_autostart_command = lambda cmd, name="CursorMagic": STATE.__setitem__("autostart", cmd)
    w.delete_autostart_command = lambda name="CursorMagic": STATE.__setitem__("autostart", "")


class FakeHider:
    def __init__(self):
        self.hidden = False
        self.reason = None

    def hide(self):
        self.hidden = True
        return True, ""

    def restore(self):
        self.hidden = False
        return True

    def should_restore(self):
        return self.reason


def main() -> int:
    install_mocks()
    import cursormagic.ui as ui

    threads: list = []

    class FakeThread:
        def __init__(self, combo, cb):
            self.combo = combo
            self.cb = cb
            self.stopped = False
            threads.append(self)

        def start_and_wait(self, timeout=1.5):
            return True

        def stop(self):
            self.stopped = True

    ui.HotkeyThread = FakeThread

    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QApplication, QMessageBox

    from cursormagic.engine import CursorEngine
    from cursormagic.theme_pack import install_from_files

    app = QApplication.instance() or QApplication([])

    def wait_until(cond, timeout=20.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            app.processEvents()
            time.sleep(0.03)
            if cond():
                return True
        return False

    def ok(cond, what, detail=""):
        if not cond:
            raise AssertionError(f"{what} {detail}")
        print("PASS:", what)

    def row_for(widget, theme_id):
        for i in range(widget.theme_list.count()):
            if widget.theme_list.item(i).data(ui.Qt.ItemDataRole.UserRole) == theme_id:
                return i
        raise AssertionError(f"theme row not found: {theme_id}")

    tmp = Path(tempfile.mkdtemp(prefix="cb_flow_"))
    zips_dir = Path(tempfile.mkdtemp(prefix="cb_zips_"))  # 放在数据目录之外，检测扫描才会收录
    try:
        eng = CursorEngine(tmp, packs_dir=tmp / "packs")
        eng.hider = FakeHider()
        test_zips = _make_test_zips(zips_dir, tmp / "fixtures")
        ok(len(test_zips) == 5, "synthetic test zips created")
        for zp in test_zips:
            eng.install_zip(zp)
        # 导入即移动：原 zip 进入统一主题包文件夹，主题库不再常驻解压源文件（files/）
        packs = sorted(p.name for p in (tmp / "packs").glob("*.zip"))
        ok(packs == sorted(zp.name for zp in test_zips), "zips moved into unified packs folder", packs)
        ok(all(not zp.exists() for zp in test_zips), "source zips no longer at original paths")
        ok(all(not (eng.theme_root(t["id"]) / "files").exists() and t.get("pack")
               and len(t.get("pack_roles") or {}) == 17 for t in eng.themes()),
           "themes reference packs instead of extracted files", [(t["id"], t.get("pack")) for t in eng.themes()])
        # 第 6 套主题：由生成的文件直接安装（模拟“已安装方案/文件夹”导入，仍为 files 模式）
        time.sleep(1.05)  # 让 imported_at 晚于 5 个测试包，列表顺序稳定
        miso_dir = tmp / "fixtures" / "Misono Mika"
        miso_files = _write_theme_dir(miso_dir, [32, 48, 64, 96, 128, 256])
        install_from_files(miso_files, "Misono Mika", eng.themes_root,
                           source=str(miso_dir), kind="installed")
        legacy = eng.build_sized("misono-mika", 48)
        ok(len(legacy) == 17, "legacy files-based theme still builds", len(legacy))
        win = ui.MainWindow(eng)
        ok(len(threads) == 2 and threads[0].combo == "Ctrl+Alt+H"
           and threads[1].combo == "Ctrl+Alt+S", "hotkeys registered (hide + quick theme switch)",
           [t.combo for t in threads])
        ok(win.theme_list.count() == 6 and win.theme_count.text() == "已安装 6 套", "6 themes listed")
        ok(win.current_theme()["scheme_name"] == "Shu Animated A", "first theme selected",
           win.current_theme()["scheme_name"])
        ok(all(win.theme_list.item(i).checkState() == ui.Qt.CheckState.Checked
               for i in range(win.theme_list.count())), "all themes checked for quick rotation by default")
        ok(win.quick_hint.text() == "已勾选 6/6 套参与轮换", "quick hint counts all themes",
           win.quick_hint.text())
        ok(eng.quick_theme_ids() == [t["id"] for t in eng.themes()], "default rotation follows theme library")

        row_c = row_for(win, "shu-animated-c")
        win.theme_list.setCurrentRow(row_c)
        ok(win.current_theme()["scheme_name"] == "Shu Animated C", "selected C",
           win.current_theme()["scheme_name"])
        ok(win._slider_px() == 48, "initial slider 48", win._slider_px())
        win.on_apply()
        ok(eng.config["active_theme"] == "shu-animated-c" and eng.config["size_px"] == 48,
           "apply C at 48", (eng.config["active_theme"], eng.config["size_px"]))
        last = [c for c in CALLS if c[0] == "active"][-1]
        ok(last[1] == "Shu Animated C" and last[2] == 48 and last[3] == 17, "active registry call",
           last[:4])
        ok(all("sized" in p and "\\48\\" in p for p in last[4]), "48 sized paths", last[4][:2])
        ok(("live_base", 32) in CALLS and ("live_cursors", 48, 17) in CALLS
           and ("acc_px", 48) in CALLS and ("basesize", 48) in CALLS,
           "live 48px applied via SetSystemCursor at base 32", [c for c in CALLS if c[0].startswith("live_")][-4:])
        ok(win.theme_list.item(row_c).text().startswith("使用中 · Shu Animated C"), "list marks in use",
           win.theme_list.item(row_c).text())

        # 非原生档 112：后台生成 + 自动应用
        win.slider.setValue(5)
        ok(win.size_value.text() == "112 px" and win.badge.text() == "高清重采样", "112 badge")
        ok(wait_until(lambda: eng.config["size_px"] == 112 and win._build_worker is None),
           "worker applies 112", eng.config["size_px"])
        last = [c for c in CALLS if c[0] == "active"][-1]
        ok(last[2] == 112 and any("\\112\\" in p for p in last[4]), "112 sized paths active",
           last[:4])
        ok(eng.cached_paths("shu-animated-c", 112) is not None, "112 cache exists")
        ok(win.status_label.text().startswith("已应用「Shu Animated C」 · 112 px"), "112 status",
           win.status_label.text())
        ok(win.badge.text() == "高清重采样", "112 badge unchanged")

        # 原生档 128
        win.slider.setValue(6)
        ok(win.badge.text() == "原生高清", "128 badge native")
        ok(wait_until(lambda: eng.config["size_px"] == 128 and win._build_worker is None),
           "worker applies 128", eng.config["size_px"])
        ok(win.status_label.text().startswith("已应用「Shu Animated C」 · 128 px"), "128 status",
           win.status_label.text())

        # 选中未应用主题 D + 拖滑块：不改系统
        n_active = len([c for c in CALLS if c[0] == "active"])
        row_d = row_for(win, "shu-animated-d")
        win.theme_list.setCurrentRow(row_d)
        ok(win.current_theme()["scheme_name"] == "Shu Animated D", "selected D")
        win.slider.setValue(4)
        ok(win.badge.text() == "原生高清", "D at 96 native")
        wait_until(lambda: False, 0.5)
        ok(eng.config["size_px"] == 128 and eng.active_theme() == "shu-animated-c",
           "inactive drag does not touch system", (eng.config["size_px"], eng.active_theme()))
        ok("应用所选" in win.status_label.text(), "inactive drag hint", win.status_label.text())
        ok(len([c for c in CALLS if c[0] == "active"]) == n_active, "no active call for inactive")
        win.on_apply()
        ok(eng.config["active_theme"] == "shu-animated-d" and eng.config["size_px"] == 96,
           "apply D at 96", (eng.config["active_theme"], eng.config["size_px"]))
        ok(win.theme_list.item(row_d).text().startswith("使用中 · Shu Animated D"), "D marked in use")

        # 快速拖动：112 生成中改成 144 → 只应用 144（临时放慢构建，保证拖动发生在生成中）
        orig_build = eng.build_sized

        def slow_build(tid, px):
            res = orig_build(tid, px)
            time.sleep(0.45)
            return res

        eng.build_sized = slow_build
        win.slider.setValue(5)
        ok(wait_until(lambda: win._build_worker is not None, 3), "112 build started")
        win.slider.setValue(7)
        ok(wait_until(lambda: eng.config["size_px"] == 144 and win._build_worker is None, 25),
           "coalesced to 144", (eng.config["size_px"], win._build_worker))
        wait_until(lambda: win._pending_build is None, 2)
        eng.build_sized = orig_build
        ok(eng.config["size_px"] == 144, "final size 144", eng.config["size_px"])
        stale = [c for c in CALLS if c[0] == "active" and c[1] == "Shu Animated D" and c[2] == 112]
        ok(not stale, "stale 112 not applied", stale)

        # 隐藏 / 恢复
        win.toggle_hide()
        ok(eng.is_hidden and win.btn_toggle.text() == "恢复指针"
           and win.state_label.text() == "指针已隐藏", "hide toggles UI")
        eng.hider.reason = "move"
        win._poll_hidden()
        ok(not eng.is_hidden and "鼠标移动" in win.status_label.text(), "auto restore on move",
           win.status_label.text())
        eng.hider.reason = None
        win.toggle_hide()
        ok(eng.is_hidden, "hide via toggle")
        win.toggle_hide()
        ok(not eng.is_hidden, "restore via toggle")

        # 开机自启动开关（HKCU Run）
        ok(not eng.autostart_enabled() and win.btn_autostart.text() == "开机自启动：关"
           and win.btn_autostart.property("on") == "false", "autostart initially off")
        win.btn_autostart.click()
        cmd = STATE["autostart"]
        ok(eng.autostart_enabled() and win.btn_autostart.text() == "开机自启动：开"
           and win.btn_autostart.property("on") == "true", "autostart toggled on in UI")
        ok(cmd.startswith('"') and cmd.endswith(' --minimized')
           and (cmd.endswith('main.py" --minimized') or "CursorMagic.exe" in cmd),
           "autostart command points to app with --minimized", cmd)
        ok("已开启开机自启动" in win.status_label.text(), "autostart on status", win.status_label.text())
        win.btn_autostart.click()
        ok(not eng.autostart_enabled() and STATE["autostart"] == ""
           and win.btn_autostart.text() == "开机自启动：关", "autostart toggled off")
        ok("已关闭开机自启动" in win.status_label.text(), "autostart off status", win.status_label.text())

        # 修改快捷键
        win.key_edit.setKeySequence(QKeySequence("Ctrl+Shift+F9"))
        win.on_save_hotkey()
        ok(eng.config["hotkey"] == "Ctrl+Shift+F9" and threads[-1].combo == "Ctrl+Shift+F9"
           and len(threads) == 3 and threads[0].stopped and not threads[1].stopped,
           "hotkey updated", eng.config["hotkey"])
        win.quick_key_edit.setKeySequence(QKeySequence("Ctrl+Shift+F10"))
        win.on_save_quick_hotkey()
        ok(eng.config["quick_hotkey"] == "Ctrl+Shift+F10" and threads[-1].combo == "Ctrl+Shift+F10"
           and len(threads) == 4 and threads[1].stopped and not threads[2].stopped,
           "quick switch hotkey updated", eng.config["quick_hotkey"])

        # 删除正在使用的主题：先还原，再删除
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
        eng.set_quick_themes([t["id"] for t in eng.themes()])
        row_d = row_for(win, "shu-animated-d")
        win.theme_list.setCurrentRow(row_d)
        ok(win.current_theme()["id"] == "shu-animated-d", "D selected for delete")
        win.on_delete_theme()
        ok(not eng.theme("shu-animated-d") and eng.config["active_theme"] is None
           and ("del_scheme", "Shu Animated D") in CALLS, "active theme deleted after restore")
        ok("shu-animated-d" not in (eng.config.get("quick_themes") or []),
           "deleted theme removed from quick rotation", eng.config.get("quick_themes"))
        ok((tmp / "packs" / "Shu Animated D.zip").exists(), "deleted theme's pack kept in unified folder")
        ok(STATE["size"] == 48 and ("restore",) in CALLS and win.theme_list.count() == 5,
           "restored baseline on delete", (STATE["size"], win.theme_list.count()))
        ok(win.slider.value() == 1 and win.size_value.text() == "48 px", "slider synced to baseline",
           (win.slider.value(), win.size_value.text()))
        ok(("acc_level", 2) in CALLS, "baseline acc cursor size restored", [c for c in CALLS if c[0] == "acc_level"])

        # 检测对话框：统一主题包文件夹里保留的 5 个包，已入库的 4 个标 already，被删的 D 可重新导入
        cands = eng.detect_local(extra_dirs=[str(eng.packs_root)], include_default=False,
                                 include_system=False)
        ok(any(c["name"] == "Shu Animated D" and c["kind"] == "zip" and not c["already"] for c in cands),
           "detected deleted theme D pack as new candidate")
        ok(sum(1 for c in cands if c["kind"] == "zip") == 5, "detected 5 zips in unified folder")
        ok(sum(1 for c in cands if c["kind"] == "zip" and c["already"]) == 4,
           "kept packs of in-library themes marked already")
        dlg = ui.DetectDialog(eng, cands)
        ok(dlg.list.count() == len(cands), "dialog lists all candidates")
        pre = [c["name"] for c in dlg.checked_candidates()]
        ok(pre == ["Shu Animated D"], "in-library unchecked, deleted D pre-checked", pre)
        for i in range(dlg.list.count()):
            it = dlg.list.item(i)
            c = it.data(ui.Qt.ItemDataRole.UserRole)
            if c["kind"] == "zip" and c["name"] == "Shu Animated A":
                it.setCheckState(ui.Qt.CheckState.Checked)
        picked = [c["name"] for c in dlg.checked_candidates()]
        ok(sorted(picked) == ["Shu Animated A", "Shu Animated D"], "manual check works", picked)
        dlg._on_import()
        ok(dlg.result() == 1 and any(c["name"] == "Shu Animated A"
                                     for c in dlg.selected_candidates), "dialog accept selection")

        # 导入未在库主题（检测 Misono 新库测试在另一脚本）
        win.on_restore()
        ok(eng.config["active_theme"] is None and ("restore",) in CALLS, "restore initial OK")

        # 快捷切换主题：勾选参与轮换的主题，热键循环应用（保持当前大小）
        win.refresh_themes()
        row_a = row_for(win, "shu-animated-a")
        row_e = row_for(win, "shu-animated-e")
        win.theme_list.item(row_a).setCheckState(ui.Qt.CheckState.Unchecked)
        win.theme_list.item(row_e).setCheckState(ui.Qt.CheckState.Unchecked)
        expected = [t["id"] for t in eng.themes() if t["id"] not in ("shu-animated-a", "shu-animated-e")]
        ok(eng.quick_theme_ids() == expected and win.quick_hint.text() == "已勾选 3/5 套参与轮换",
           "checkbox selection saved to quick rotation", (eng.quick_theme_ids(), win.quick_hint.text()))
        win._quick_bridge.triggered.emit()  # 模拟全局快捷键触发
        ok(eng.config["active_theme"] == "shu-animated-b" and eng.config["size_px"] == 48
           and win.current_theme_id() == "shu-animated-b", "quick hotkey applies first checked theme B",
           (eng.config["active_theme"], eng.config["size_px"], win.current_theme_id()))
        ok("已切换「Shu Animated B」 · 48 px · 轮换 1/3" == win.status_label.text(),
           "quick switch status", win.status_label.text())
        win.quick_switch_theme()
        ok(eng.config["active_theme"] == "shu-animated-c" and win.current_theme_id() == "shu-animated-c"
           and "轮换 2/3" in win.status_label.text(), "quick switch advances to C", win.status_label.text())
        win._quick_bridge.triggered.emit()
        ok(eng.config["active_theme"] == "misono-mika" and win.current_theme_id() == "misono-mika"
           and "Misono Mika" in win.status_label.text() and "轮换 3/3" in win.status_label.text(),
           "quick switch advances to legacy files theme", win.status_label.text())
        win._quick_bridge.triggered.emit()
        ok(eng.config["active_theme"] == "shu-animated-b", "quick switch wraps around", eng.config["active_theme"])
        # 全部取消勾选：给出提示且不改系统
        for i in range(win.theme_list.count()):
            win.theme_list.item(i).setCheckState(ui.Qt.CheckState.Unchecked)
        ok(eng.quick_theme_ids() == [] and win.quick_hint.text() == "未勾选主题，快捷切换不可用",
           "empty quick rotation hint", win.quick_hint.text())
        before = eng.config["active_theme"]
        win._quick_bridge.triggered.emit()
        ok(eng.config["active_theme"] == before and "没有可切换的主题" in win.status_label.text(),
           "empty selection blocks quick switch", win.status_label.text())
        # 恢复默认“全部参与”
        eng.config["quick_themes"] = None
        eng.save_config()
        win.refresh_themes()
        ok(all(win.theme_list.item(i).checkState() == ui.Qt.CheckState.Checked
               for i in range(win.theme_list.count()))
           and win.quick_hint.text() == "已勾选 5/5 套参与轮换", "quick rotation reset to all",
           win.quick_hint.text())

        # 从统一主题包文件夹重新导入被删的 D：包留在原处，不重复移动
        d_pack = tmp / "packs" / "Shu Animated D.zip"
        th_d = eng.install_zip(d_pack)
        ok(d_pack.exists() and th_d["pack"] == "Shu Animated D.zip" and th_d["id"] == "shu-animated-d",
           "re-import from unified folder keeps pack in place", (d_pack.exists(), th_d.get("pack")))
        ok(not (eng.theme_root("shu-animated-d") / "files").exists(), "re-import still references pack only")
        # 防御：主题包被手动移走后给出清晰报错（不影响已缓存尺寸）
        missing_pack = eng.packs_root / th_d["pack"]
        hidden = eng.packs_root / "Shu Animated D.zip.off"
        missing_pack.rename(hidden)
        try:
            eng.build_sized("shu-animated-d", 64)
            ok(False, "missing pack should raise")
        except FileNotFoundError as exc:
            ok("主题包文件缺失" in str(exc), "missing pack gives clear error", str(exc))
        finally:
            hidden.rename(missing_pack)

        # 默认统一文件夹路径（不改真实目录）
        from cursormagic.engine import default_packs_dir
        dp = default_packs_dir()
        ok(dp.name == "主题包" and dp.parent.name == "CursorMagic", "default packs dir is 文档\\CursorMagic\\主题包", str(dp))

        # 旧版 CursorBox 数据目录 / 主题包目录自动迁移到 CursorMagic
        from cursormagic import engine as engmod
        mig_root = Path(tmp) / "migrate"
        old_home = mig_root / "Local" / "CursorBox"
        (old_home / "themes" / "x").mkdir(parents=True)
        (old_home / "config.json").write_text('{"hotkey":"Ctrl+Alt+H"}', encoding="utf-8")
        (old_home / "themes" / "x" / "marker.txt").write_text("ok", encoding="utf-8")
        saved_env = {k: os.environ.get(k) for k in (
            "LOCALAPPDATA", "CURSORMAGIC_HOME", "CURSORBOX_HOME",
            "CURSORMAGIC_PACKS_DIR", "CURSORBOX_PACKS_DIR")}
        try:
            os.environ["LOCALAPPDATA"] = str(mig_root / "Local")
            for k in ("CURSORMAGIC_HOME", "CURSORBOX_HOME", "CURSORMAGIC_PACKS_DIR", "CURSORBOX_PACKS_DIR"):
                os.environ.pop(k, None)
            new_home = engmod.default_home()
            ok(new_home == mig_root / "Local" / "CursorMagic" and not old_home.exists()
               and (new_home / "themes" / "x" / "marker.txt").exists(),
               "legacy home migrated to CursorMagic", str(new_home))
            docs = mig_root / "Docs"
            (docs / "CursorBox" / "主题包").mkdir(parents=True)
            (docs / "CursorBox" / "主题包" / "p.zip").write_bytes(b"zip")
            did = engmod.migrate_legacy_packs_dir(docs)
            ok(did and (docs / "CursorMagic" / "主题包" / "p.zip").exists()
               and not (docs / "CursorBox").exists(), "legacy packs dir migrated")
            ok(engmod.migrate_legacy_packs_dir(docs) is False, "packs migration idempotent")
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        # CursorHider 的恢复钩子：启用主题时先走 on_restore（原生大尺寸重换入）
        h = w.CursorHider(Path(tmp) / "hider_blank.cur")
        h.hidden = True
        h.on_restore = lambda: (CALLS.append(("hook_restore",)) or True)
        ok(h.restore() and not h.hidden and ("hook_restore",) in CALLS, "hider uses on_restore hook")
        win.shutdown()
        print("ALL OFFSCREEN FLOW TESTS PASSED")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(zips_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
