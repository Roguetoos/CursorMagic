"""CursorMagic 入口：托盘应用；另带两个开发/验证用命令行模式。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="CursorMagic", description="Windows 鼠标指针工具箱（自用版）")
    parser.add_argument("--home", default=None, help="数据目录（默认 %LOCALAPPDATA%\\CursorMagic）")
    parser.add_argument("--packs-dir", default=None,
                        help="[开发] 统一主题包文件夹（默认 文档\\CursorMagic\\主题包）")
    parser.add_argument("--import-zip", nargs="+", metavar="ZIP", help="[命令行] 解析并安装主题包后退出，不改系统设置")
    parser.add_argument("--autostart", choices=["on", "off"], default=None,
                        help="[命令行] 开启 / 关闭开机自启动后退出")
    parser.add_argument("--minimized", action="store_true",
                        help="启动后只驻留托盘，不显示主窗口（开机自启动使用）")
    parser.add_argument("--screenshot", metavar="PNG", help="[开发] 离屏渲染界面截图后退出")
    parser.add_argument("--theme", default=None, help="[开发] 截图时模拟选中的主题 id")
    parser.add_argument("--size", type=int, default=96, help="[开发] 截图时模拟的指针像素大小")
    args = parser.parse_args()

    if args.autostart:
        from cursormagic.engine import CursorEngine
        engine = CursorEngine(args.home, packs_dir=args.packs_dir)
        ok, msg = engine.set_autostart(args.autostart == "on")
        print(msg)
        return 0 if ok else 1

    if args.import_zip:
        from cursormagic.engine import CursorEngine
        engine = CursorEngine(args.home, packs_dir=args.packs_dir)
        out = []
        for zp in args.import_zip:
            try:
                th = engine.install_zip(zp)
                out.append({k: th.get(k) for k in ("id", "scheme_name", "roles", "missing", "sizes", "frames", "frame_ms", "preview_count", "warnings")})
            except Exception as exc:
                out.append({"zip": zp, "error": str(exc)})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication

    from cursormagic.engine import CursorEngine
    from cursormagic.ui import QSS, MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("CursorMagic")
    app.setStyle("Fusion")
    if args.screenshot:
        for fp in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf"):
            if os.path.exists(fp):
                QFontDatabase.addApplicationFont(fp)
    font = QFont("Microsoft YaHei UI")
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(QSS)

    engine = CursorEngine(args.home, packs_dir=args.packs_dir)
    screenshot_mode = bool(args.screenshot)

    if screenshot_mode:
        themes = engine.themes()
        engine.config["active_theme"] = args.theme or (themes[0]["id"] if themes else None)
        engine.config["size_px"] = args.size
        win = MainWindow(engine, readonly_ui=True)
        win._syncing = True
        win.slider.setValue(max(0, min(14, round((args.size - 32) / 16))))
        win._syncing = False
        win._update_badge()
        win.show()

        def grab() -> None:
            pm = win.grab()
            pm.save(args.screenshot, "PNG")
            print("saved", args.screenshot, pm.width(), pm.height())
            win.shutdown()
            app.quit()

        QTimer.singleShot(800, grab)
        return app.exec()

    win = MainWindow(engine)
    app.aboutToQuit.connect(win.shutdown)
    if args.minimized and win.tray is not None:
        pass  # 静默驻留托盘（登录自启动）
    else:
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
