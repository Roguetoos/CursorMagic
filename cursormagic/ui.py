"""CursorMagic 界面：主窗口 + 托盘 + 快捷键桥接 + 主题检测对话框（简约 · 比安奇绿）。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QSlider,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import __version__
from .engine import NATIVE_SIZES, SIZE_STEPS, CursorEngine
from .win32 import HotkeyThread

# 比安奇绿（Bianchi Celeste）配色
C_BG = "#F6F9F9"
C_CARD = "#FFFFFF"
C_BORDER = "#DDE9E8"
C_CELESTE = "#63C5C9"
C_DEEP = "#0E4F4C"
C_SOFT = "#E4F5F5"
C_TEXT = "#17302F"
C_MUTED = "#5F7776"
C_WARN_BG = "#FBF1E3"
C_WARN_FG = "#9A5B12"
C_ERR = "#B0463C"

QSS = f"""
QWidget#root {{ background: {C_BG}; }}
QLabel {{ color: {C_TEXT}; }}
QLabel#title {{ font-size: 22px; font-weight: 700; color: {C_DEEP}; }}
QLabel#subtitle {{ color: {C_MUTED}; font-size: 12px; }}
QLabel#version {{ color: {C_DEEP}; background: {C_SOFT}; border: 1px solid #CBE9EA;
                  border-radius: 9px; padding: 3px 10px; font-size: 11px; font-weight: 600; }}
QFrame#card {{ background: {C_CARD}; border: 1px solid {C_BORDER}; border-radius: 14px; }}
QLabel#cardTitle {{ font-size: 13px; font-weight: 600; color: {C_DEEP}; }}
QLabel#muted {{ color: {C_MUTED}; font-size: 12px; }}
QLabel#hint {{ color: #6C8483; font-size: 11px; }}
QLabel#bigValue {{ font-size: 24px; font-weight: 700; color: {C_DEEP}; }}
QLabel#badge {{ border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600;
                background: {C_SOFT}; color: {C_DEEP}; border: 1px solid #CBE9EA; }}
QLabel#badge[warn="true"] {{ background: {C_WARN_BG}; color: {C_WARN_FG}; border-color: #F0D9B5; }}
QLabel#state {{ border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600;
                background: #EEF4F3; color: {C_MUTED}; border: 1px solid #E1ECEB; }}
QLabel#state[hidden="true"] {{ background: {C_SOFT}; color: {C_DEEP}; border-color: {C_CELESTE}; }}
QLabel#previewTile {{ background: #EEF8F8; border: 1px solid #D5EDEE; border-radius: 16px; }}
QLabel#themeName {{ font-size: 15px; font-weight: 600; color: {C_DEEP}; }}
QLabel#status {{ color: {C_MUTED}; font-size: 12px; }}
QLabel#status[error="true"] {{ color: {C_ERR}; }}
QListWidget {{ background: #FBFDFD; border: 1px solid #E3EFEE; border-radius: 10px; padding: 4px;
               outline: none; font-size: 12px; color: {C_TEXT}; }}
QListWidget::item {{ padding: 7px 9px; border-radius: 8px; color: {C_TEXT}; }}
QListWidget::item:selected {{ background: {C_SOFT}; color: {C_DEEP}; }}
QListWidget::item:hover {{ background: #F2FAFA; }}
QPushButton {{ font-size: 13px; border-radius: 8px; padding: 8px 14px; }}
QPushButton#primary {{ background: {C_DEEP}; color: #ffffff; border: 1px solid {C_DEEP}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #12615C; border-color: #12615C; }}
QPushButton#primary:pressed {{ background: #0A3E3B; }}
QPushButton#primary:disabled {{ background: #B9D5D3; border-color: #B9D5D3; }}
QPushButton#secondary {{ background: #ffffff; color: {C_DEEP}; border: 1px solid #CFE5E5; }}
QPushButton#secondary:hover {{ background: #F0F9F9; border-color: {C_CELESTE}; }}
QPushButton#ghost {{ background: transparent; color: {C_MUTED}; border: none; padding: 8px 8px; }}
QPushButton#ghost:hover {{ color: {C_DEEP}; background: {C_SOFT}; border-radius: 8px; }}
QPushButton#linkDanger {{ background: transparent; border: none; color: {C_MUTED}; font-size: 11px; padding: 2px 6px; }}
QPushButton#linkDanger:hover {{ color: {C_ERR}; }}
QPushButton#link {{ background: transparent; border: none; color: {C_MUTED}; font-size: 11px; padding: 2px 6px; }}
QPushButton#link:hover {{ color: {C_DEEP}; }}
QPushButton#toggle {{ background: {C_DEEP}; color: #ffffff; border: 1px solid {C_DEEP}; font-weight: 600; padding: 9px 18px; }}
QPushButton#toggle:hover {{ background: #12615C; }}
QPushButton#toggle[hidden="true"] {{ background: {C_CELESTE}; color: #08302E; border-color: {C_CELESTE}; }}
QPushButton#toggle[hidden="true"]:hover {{ background: #55B8BC; }}
QPushButton#autoStart {{ background: #ffffff; color: {C_MUTED}; border: 1px solid {C_BORDER};
                         border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 600; }}
QPushButton#autoStart:hover {{ color: {C_DEEP}; border-color: {C_CELESTE}; }}
QPushButton#autoStart[on="true"] {{ background: {C_SOFT}; color: {C_DEEP}; border-color: {C_CELESTE}; }}
QSlider::groove:horizontal {{ height: 6px; background: #DCEBEA; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {C_CELESTE}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 9px;
                              background: #ffffff; border: 2px solid {C_DEEP}; }}
QSlider::handle:horizontal:hover {{ background: {C_SOFT}; }}
QKeySequenceEdit {{ background: #ffffff; border: 1px solid #D5E5E4; border-radius: 8px;
                    padding: 5px 8px; font-size: 13px; font-weight: 600; color: {C_DEEP}; }}
QKeySequenceEdit:focus {{ border-color: {C_CELESTE}; }}
QMenu {{ background: #ffffff; border: 1px solid {C_BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 6px; color: {C_TEXT}; }}
QMenu::item:selected {{ background: {C_SOFT}; color: {C_DEEP}; }}
QDialog {{ background: {C_BG}; }}
"""


class HotkeyBridge(QObject):
    triggered = Signal()


class BuildWorker(QThread):
    """后台生成指定像素的指针文件（不碰注册表）。"""

    built = Signal(int, int, bool, str, object)  # seq, px, ok, error, paths

    def __init__(self, engine: CursorEngine, theme_id: str, px: int, seq: int, parent=None):
        super().__init__(parent)
        self._engine = engine
        self._theme_id = theme_id
        self._px = px
        self._seq = seq

    def run(self) -> None:
        try:
            paths = self._engine.build_sized(self._theme_id, self._px)
            self.built.emit(self._seq, self._px, True, "", paths)
        except Exception as exc:  # noqa: BLE001
            self.built.emit(self._seq, self._px, False, str(exc), None)


def make_app_icon(size: int = 64) -> QIcon:
    """程序化绘制图标：比安奇绿圆角方块 + 深青指针箭头。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.24, size * 0.24)
    p.fillPath(path, QColor(C_CELESTE))
    pts = [
        (0.30, 0.15), (0.72, 0.52), (0.52, 0.55), (0.65, 0.82),
        (0.53, 0.87), (0.40, 0.61), (0.27, 0.78),
    ]
    poly = QPolygonF([QPointF(x * size, y * size) for x, y in pts])
    pen = QPen(QColor(C_DEEP), max(1.2, size * 0.045))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QColor(C_DEEP))
    p.drawPolygon(poly)
    p.end()
    return QIcon(pm)


class PreviewTile(QLabel):
    """按 .ani 帧率轮播主题预览。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("previewTile")
        self.setFixedSize(96, 96)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._frames: list[QPixmap] = []
        self._scaled: list[QPixmap] = []
        self._idx = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._next)
        self.setText("—")

    def set_frames(self, paths: list[str], ms: int = 83, size: int = 72) -> None:
        self._timer.stop()
        self._frames, self._scaled, self._idx = [], [], 0
        for p in paths:
            pm = QPixmap(str(p))
            if not pm.isNull():
                self._frames.append(pm)
                self._scaled.append(pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        if not self._frames:
            self.setPixmap(QPixmap())
            self.setText("—")
            return
        self.setText("")
        self.setPixmap(self._scaled[0])
        if len(self._frames) > 1:
            self._timer.start(max(40, int(ms or 83)))

    def _next(self) -> None:
        self._idx = (self._idx + 1) % len(self._scaled)
        self.setPixmap(self._scaled[self._idx])

    def stop(self) -> None:
        self._timer.stop()


class ScaleBar(QWidget):
    """滑块下方的刻度条：高亮原生档位，标注常用像素值。"""

    def __init__(self, steps: list[int], native: list[int] | None = None, parent=None):
        super().__init__(parent)
        self._steps = steps
        self._native: set[int] = set(native or [])
        self.setFixedHeight(28)

    def set_native(self, native: list[int]) -> None:
        native_set = set(int(x) for x in (native or []))
        if native_set != self._native:
            self._native = native_set
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, n = self.width(), len(self._steps)
        left, right, y = 8.0, 8.0, 6.0
        font = p.font()
        font.setPointSizeF(8.0)
        p.setFont(font)
        labels = {0, 2, 4, 6, 10, 14}
        for i, px in enumerate(self._steps):
            x = left + (w - left - right) * i / max(1, n - 1)
            nat = px in self._native
            p.setPen(QPen(QColor(C_CELESTE if nat else "#D3E5E4"), 2.0 if nat else 1.0))
            p.drawLine(QPointF(x, y - 2), QPointF(x, y + 3))
            if i in labels:
                p.setPen(QColor(C_MUTED))
                txt = str(px)
                tw = p.fontMetrics().horizontalAdvance(txt)
                p.drawText(QPointF(x - tw / 2, 22), txt)
        p.end()


def _set_prop(widget: QWidget, name: str, value: str) -> None:
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class DetectDialog(QDialog):
    """检测本机主题对话框：列出候选，可再选文件夹扫描，勾选后导入。"""

    def __init__(self, engine: CursorEngine, candidates: list[dict], parent=None):
        super().__init__(parent)
        self.engine = engine
        self.candidates: list[dict] = []
        self._checked: dict[str, bool] = {}
        self.selected_candidates: list[dict] = []
        self.setWindowTitle("检测本机指针主题")
        self.resize(680, 460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel("检测本机指针主题")
        t.setObjectName("title")
        lay.addWidget(t)
        d = QLabel("扫描系统已安装方案、桌面/下载/文档与已保存的扫描目录；主题可以是压缩包、解压文件夹或散装 .cur / .ani。导入的 zip 会移入统一主题包文件夹，Install.inf 只读解析，不会执行。")
        d.setObjectName("muted")
        d.setWordWrap(True)
        lay.addWidget(d)

        self.info = QLabel("")
        self.info.setObjectName("muted")
        lay.addWidget(self.info)

        self.list = QListWidget()
        self.list.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_folder = QPushButton("扫描其他文件夹…")
        self.btn_folder.setObjectName("secondary")
        self.btn_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_folder.clicked.connect(self._choose_folder)
        row.addWidget(self.btn_folder)
        row.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("ghost")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_cancel)
        self.btn_import = QPushButton("导入所选")
        self.btn_import.setObjectName("primary")
        self.btn_import.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import.clicked.connect(self._on_import)
        row.addWidget(self.btn_import)
        lay.addLayout(row)

        self.set_candidates(candidates)

    def _label(self, c: dict) -> str:
        sizes = c.get("sizes") or []
        size_txt = "/".join(str(s) for s in sizes) if sizes else "?"
        label = (f"{c['name']}   ·   {c['source_label']}   ·   {c['role_count']}/17 类"
                 f"   ·   {size_txt} px")
        if c.get("already"):
            label += "   ·   已在库中"
        return label

    def set_candidates(self, candidates: list[dict]) -> None:
        self.candidates = list(candidates)
        self.list.blockSignals(True)
        self.list.clear()
        for c in candidates:
            item = QListWidgetItem(self._label(c))
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = self._checked.get(c["key"], not c.get("already"))
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            item.setToolTip(c.get("path", ""))
            item.setSizeHint(QSize(0, 34))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.info.setText(f"找到 {len(candidates)} 个候选主题；勾选要加入主题库的项")
        self.btn_import.setEnabled(bool(candidates))

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        c = item.data(Qt.ItemDataRole.UserRole)
        if c:
            self._checked[c["key"]] = item.checkState() == Qt.CheckState.Checked

    def checked_candidates(self) -> list[dict]:
        out: list[dict] = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                c = item.data(Qt.ItemDataRole.UserRole)
                if c:
                    out.append(c)
        return out

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择要扫描的文件夹", str(Path.home()))
        if not folder:
            return
        self.engine.add_scan_dir(folder)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            cands = self.engine.detect_local()
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "扫描失败", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.set_candidates(cands)

    def _on_import(self) -> None:
        self.selected_candidates = self.checked_candidates()
        if not self.selected_candidates:
            self.info.setText("还没有勾选任何主题")
            return
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, engine: CursorEngine, readonly_ui: bool = False):
        super().__init__()
        self.engine = engine
        self.readonly_ui = readonly_ui
        self.setWindowTitle(f"CursorMagic V{__version__}")
        self.setWindowIcon(make_app_icon(64))
        self.resize(780, 760)
        self.setAcceptDrops(True)
        self._syncing = False
        self._refreshing_themes = False
        self._hotkey_thread: HotkeyThread | None = None
        self._quick_hotkey_thread: HotkeyThread | None = None
        self._quit_requested = False
        self._tray_tip_shown = False
        self._bridge = HotkeyBridge(self)
        self._bridge.triggered.connect(self.toggle_hide)
        self._quick_bridge = HotkeyBridge(self)
        self._quick_bridge.triggered.connect(self.quick_switch_theme)

        # 后台生成尺寸
        self._build_worker: BuildWorker | None = None
        self._build_seq = 0
        self._build_target: str | None = None
        self._pending_build: tuple[str, int] | None = None

        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.timeout.connect(self._apply_size)
        self._hide_timer = QTimer(self)
        self._hide_timer.setInterval(80)
        self._hide_timer.timeout.connect(self._poll_hidden)
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.status_label.setText(""))

        self._build_ui()
        self._init_tray()
        self.refresh_themes(select_active=True)
        self.refresh_state()
        if not self.readonly_ui:
            self._register_hotkey(self.engine.config.get("hotkey", "Ctrl+Alt+H"), initial=True)
            self._register_quick_hotkey(self.engine.config.get("quick_hotkey", "Ctrl+Alt+S"), initial=True)
            # 启动时把已启用的主题按保存尺寸重新换入（保证锁屏/重启后仍是原生清晰位图）
            QTimer.singleShot(150, self._reapply_saved_on_start)

    # ------------------------------------------------------------------ 拖放
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        md = event.mimeData()
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        if self.readonly_ui:
            return
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        zips = [p for p in urls if Path(p).is_file() and p.lower().endswith(".zip")]
        dirs = [p for p in urls if Path(p).is_dir()]
        if zips:
            self._import_zips(zips)
        if dirs:
            self._open_detect_dialog(extra_dirs=dirs)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 18, 22, 12)
        outer.setSpacing(12)

        # 顶部标题
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        t = QLabel("CursorMagic")
        t.setObjectName("title")
        st = QLabel("指针大小 · 主题 · 一键隐藏")
        st.setObjectName("subtitle")
        titles.addWidget(t)
        titles.addWidget(st)
        header.addLayout(titles)
        header.addStretch(1)
        self.btn_autostart = QPushButton("")
        self.btn_autostart.setObjectName("autoStart")
        self.btn_autostart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_autostart.clicked.connect(self.on_toggle_autostart)
        header.addWidget(self.btn_autostart, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(6)
        ver = QLabel(f"V{__version__}")
        ver.setObjectName("version")
        header.addWidget(ver, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(header)

        # ---- 卡片 1：指针大小 ----
        card1 = QFrame()
        card1.setObjectName("card")
        v1 = QVBoxLayout(card1)
        v1.setContentsMargins(18, 14, 18, 12)
        v1.setSpacing(6)
        row = QHBoxLayout()
        ct = QLabel("指针大小")
        ct.setObjectName("cardTitle")
        row.addWidget(ct)
        row.addSpacing(8)
        self.badge = QLabel("原生高清")
        self.badge.setObjectName("badge")
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        self.size_value = QLabel("48 px")
        self.size_value.setObjectName("bigValue")
        row.addWidget(self.size_value)
        v1.addLayout(row)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(SIZE_STEPS) - 1)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(1)
        self.slider.valueChanged.connect(self._on_slider_changed)
        v1.addWidget(self.slider)

        self.scale_bar = ScaleBar(SIZE_STEPS, NATIVE_SIZES)
        v1.addWidget(self.scale_bar)

        self.size_hint = QLabel("")
        self.size_hint.setObjectName("hint")
        self.size_hint.setWordWrap(True)
        v1.addWidget(self.size_hint)
        outer.addWidget(card1)

        # ---- 卡片 2：指针主题 ----
        card2 = QFrame()
        card2.setObjectName("card")
        v2 = QVBoxLayout(card2)
        v2.setContentsMargins(18, 14, 18, 14)
        v2.setSpacing(8)
        row2 = QHBoxLayout()
        ct2 = QLabel("指针主题")
        ct2.setObjectName("cardTitle")
        row2.addWidget(ct2)
        row2.addStretch(1)
        self.btn_packs = QPushButton("主题包文件夹")
        self.btn_packs.setObjectName("link")
        self.btn_packs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_packs.setToolTip(f"打开统一存放主题包的文件夹：{self.engine.packs_root}")
        self.btn_packs.clicked.connect(self.on_open_packs_dir)
        row2.addWidget(self.btn_packs)
        self.btn_delete_theme = QPushButton("删除所选")
        self.btn_delete_theme.setObjectName("linkDanger")
        self.btn_delete_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_theme.setToolTip("从主题库移除条目和尺寸缓存；主题包仍保留在统一主题包文件夹")
        self.btn_delete_theme.clicked.connect(self.on_delete_theme)
        row2.addWidget(self.btn_delete_theme)
        self.theme_count = QLabel("已安装 0 套")
        self.theme_count.setObjectName("muted")
        row2.addWidget(self.theme_count)
        v2.addLayout(row2)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.preview = PreviewTile()
        body.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.theme_name = QLabel("还没有主题")
        self.theme_name.setObjectName("themeName")
        info.addWidget(self.theme_name)
        self.theme_meta = QLabel("点「导入包…」或「检测本机…」添加主题")
        self.theme_meta.setObjectName("muted")
        self.theme_meta.setWordWrap(True)
        info.addWidget(self.theme_meta)
        info.addStretch(1)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_apply = QPushButton("应用所选")
        self.btn_apply.setObjectName("primary")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setToolTip("把选中的主题按当前大小应用到系统")
        self.btn_apply.clicked.connect(self.on_apply)
        self.btn_import = QPushButton("导入包…")
        self.btn_import.setObjectName("secondary")
        self.btn_import.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import.setToolTip("选择 zip 主题包导入（会移入统一的主题包文件夹，可多选）")
        self.btn_import.clicked.connect(self.on_import)
        self.btn_detect = QPushButton("检测本机…")
        self.btn_detect.setObjectName("secondary")
        self.btn_detect.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detect.setToolTip("扫描系统已安装方案与本机上的主题包（压缩包或文件夹）")
        self.btn_detect.clicked.connect(lambda: self._open_detect_dialog())
        self.btn_restore = QPushButton("还原初始")
        self.btn_restore.setObjectName("ghost")
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.setToolTip("恢复到使用 CursorMagic 之前的指针设置")
        self.btn_restore.clicked.connect(self.on_restore)
        btns.addWidget(self.btn_apply)
        btns.addWidget(self.btn_import)
        btns.addWidget(self.btn_detect)
        btns.addWidget(self.btn_restore)
        btns.addStretch(1)
        info.addLayout(btns)
        body.addLayout(info, 1)
        v2.addLayout(body)

        # 快捷切换：热键 + 勾选参与轮换的主题
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        quick_cap = QLabel("快捷切换")
        quick_cap.setObjectName("muted")
        quick_cap.setToolTip("按一次全局快捷键，按当前指针大小切换到下一套已勾选的主题")
        quick_row.addWidget(quick_cap)
        self.quick_key_edit = QKeySequenceEdit()
        self.quick_key_edit.setFixedWidth(150)
        self.quick_key_edit.setToolTip("主题快捷切换热键（全局有效，保留当前指针大小）")
        try:
            self.quick_key_edit.setMaximumSequenceLength(1)
        except Exception:
            pass
        self.quick_key_edit.setKeySequence(QKeySequence.fromString(
            self.engine.config.get("quick_hotkey", "Ctrl+Alt+S"), QKeySequence.SequenceFormat.PortableText))
        quick_row.addWidget(self.quick_key_edit)
        self.btn_save_quick_key = QPushButton("保存")
        self.btn_save_quick_key.setObjectName("secondary")
        self.btn_save_quick_key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_quick_key.setToolTip("保存主题快捷切换热键")
        self.btn_save_quick_key.clicked.connect(self.on_save_quick_hotkey)
        quick_row.addWidget(self.btn_save_quick_key)
        quick_row.addStretch(1)
        self.quick_hint = QLabel("")
        self.quick_hint.setObjectName("hint")
        quick_row.addWidget(self.quick_hint)
        v2.addLayout(quick_row)

        self.theme_list = QListWidget()
        self.theme_list.setIconSize(QSize(26, 26))
        self.theme_list.setToolTip("勾选复选框的主题会加入快捷切换轮换；双击应用主题")
        self.theme_list.currentItemChanged.connect(self._on_theme_selected)
        self.theme_list.itemChanged.connect(self._on_theme_check_changed)
        self.theme_list.itemDoubleClicked.connect(lambda *_: self.on_apply())
        self.theme_list.setVisible(False)
        v2.addWidget(self.theme_list)
        outer.addWidget(card2)

        # ---- 卡片 3：隐藏指针 ----
        card3 = QFrame()
        card3.setObjectName("card")
        v3 = QVBoxLayout(card3)
        v3.setContentsMargins(18, 14, 18, 14)
        v3.setSpacing(8)
        row3 = QHBoxLayout()
        ct3 = QLabel("隐藏指针")
        ct3.setObjectName("cardTitle")
        row3.addWidget(ct3)
        row3.addStretch(1)
        self.state_label = QLabel("就绪")
        self.state_label.setObjectName("state")
        row3.addWidget(self.state_label)
        v3.addLayout(row3)

        self.hint3 = QLabel("")
        self.hint3.setObjectName("hint")
        self.hint3.setWordWrap(True)
        v3.addWidget(self.hint3)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        hk_cap = QLabel("快捷键")
        hk_cap.setObjectName("muted")
        hk_row.addWidget(hk_cap)
        self.key_edit = QKeySequenceEdit()
        self.key_edit.setFixedWidth(180)
        try:
            self.key_edit.setMaximumSequenceLength(1)
        except Exception:
            pass
        self.key_edit.setKeySequence(QKeySequence.fromString(
            self.engine.config.get("hotkey", "Ctrl+Alt+H"), QKeySequence.SequenceFormat.PortableText))
        hk_row.addWidget(self.key_edit)
        self.btn_save_key = QPushButton("保存")
        self.btn_save_key.setObjectName("secondary")
        self.btn_save_key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_key.clicked.connect(self.on_save_hotkey)
        hk_row.addWidget(self.btn_save_key)
        hk_row.addStretch(1)
        self.btn_toggle = QPushButton("立即隐藏指针")
        self.btn_toggle.setObjectName("toggle")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self.toggle_hide)
        hk_row.addWidget(self.btn_toggle)
        v3.addLayout(hk_row)
        outer.addWidget(card3)

        # 底部状态栏
        foot = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("status")
        self.status_label.setMinimumHeight(18)
        foot.addWidget(self.status_label, 1)
        foot_tip = QLabel("单进程 · 免管理员 · 空闲零轮询")
        foot_tip.setObjectName("muted")
        foot.addWidget(foot_tip)
        outer.addLayout(foot)
        outer.addStretch(1)
        self._refresh_hotkey_texts()
        self._refresh_autostart()

    # ------------------------------------------------------------------ 提示信息
    def show_status(self, msg: str, error: bool = False) -> None:
        self.status_label.setText(msg)
        _set_prop(self.status_label, "error", "true" if error else "false")
        self._status_timer.start(7000 if error else 5000)

    # ------------------------------------------------------------------ 开机自启动
    def _refresh_autostart(self) -> None:
        on = self.engine.autostart_enabled()
        self.btn_autostart.setText("开机自启动：开" if on else "开机自启动：关")
        self.btn_autostart.setToolTip(
            "已写入当前用户启动项（HKCU\\...\\Run），登录后自动在托盘运行并校准已应用的指针；点击关闭"
            if on else
            "点击开启：登录 Windows 后自动在托盘运行并校准已应用的指针（只写当前用户注册表，免管理员）"
        )
        _set_prop(self.btn_autostart, "on", "true" if on else "false")

    def on_toggle_autostart(self) -> None:
        if self.readonly_ui:
            return
        ok, msg = self.engine.set_autostart(not self.engine.autostart_enabled())
        self._refresh_autostart()
        self.show_status(msg, error=not ok)

    def _refresh_hotkey_texts(self) -> None:
        combo = self.engine.config.get("hotkey", "Ctrl+Alt+H")
        pretty = combo.replace("+", " + ")
        q_combo = self.engine.config.get("quick_hotkey", "Ctrl+Alt+S")
        q_pretty = q_combo.replace("+", " + ")
        secs = int(self.engine.config.get("hide_timeout_ms", 10000) / 1000)
        self.hint3.setText(
            f"按 {pretty} 隐藏指针，被挡住的提示立刻露出；移动鼠标、点击、再按一次或 {secs} 秒后自动恢复。"
        )
        if hasattr(self, "act_hide"):
            self.act_hide.setText(f"隐藏 / 恢复指针   ({pretty})")
        if hasattr(self, "act_quick"):
            self.act_quick.setText(f"快捷切换主题   ({q_pretty})")
        self._update_toggle_button()

    def _update_toggle_button(self) -> None:
        hidden = self.engine.is_hidden
        self.btn_toggle.setText("恢复指针" if hidden else "立即隐藏指针")
        _set_prop(self.btn_toggle, "hidden", "true" if hidden else "false")
        self.state_label.setText("指针已隐藏" if hidden else "就绪")
        _set_prop(self.state_label, "hidden", "true" if hidden else "false")

    # ------------------------------------------------------------------ 主题列表
    def refresh_themes(self, select_active: bool = False, select_id: str | None = None) -> None:
        themes = self.engine.themes()
        active = self.engine.config.get("active_theme")
        self.theme_count.setText(f"已安装 {len(themes)} 套")
        self._refreshing_themes = True
        self.theme_list.blockSignals(True)
        self.theme_list.clear()
        keep = select_id or (self.current_theme_id() if not select_active else None)
        target_row = -1
        for i, th in enumerate(themes):
            prefix = "使用中 · " if th["id"] == active else ""
            sizes = th.get("sizes") or []
            desc = (
                f"{prefix}{th['scheme_name']}    ·    {len(th.get('roles', []))}/17 类"
                f" · {th.get('frames', 0)} 帧 · {len(sizes)} 档尺寸"
            )
            item = QListWidgetItem(desc)
            item.setData(Qt.ItemDataRole.UserRole, th["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if self.engine.theme_in_quick(th["id"]) else Qt.CheckState.Unchecked
            )
            first = self.themes_root_path(th["id"]) / "preview" / "00.png"
            if first.exists():
                item.setIcon(QIcon(str(first)))
            item.setSizeHint(QSize(0, 40))
            self.theme_list.addItem(item)
            if (select_id and th["id"] == select_id) or (not select_id and keep and th["id"] == keep):
                target_row = i
        if themes and target_row < 0:
            if select_active and active:
                target_row = next((i for i, th in enumerate(themes) if th["id"] == active), 0)
            else:
                target_row = 0
        self.theme_list.blockSignals(False)
        self._refreshing_themes = False
        rows = max(1, min(3, len(themes)))
        self.theme_list.setFixedHeight(12 + 40 * rows)
        self.theme_list.setVisible(bool(themes))
        self._refresh_quick_hint()
        if target_row >= 0:
            self.theme_list.setCurrentRow(target_row)
            self._on_theme_selected(self.theme_list.currentItem(), None)
        else:
            self.preview.set_frames([])
            self.theme_name.setText("还没有主题")
            self.theme_meta.setText("点「导入包…」或「检测本机…」添加主题")
            self._update_badge()

    def themes_root_path(self, theme_id: str) -> Path:
        return self.engine.themes_root / theme_id

    # ------------------------------------------------------------------ 快捷切换主题
    def _refresh_quick_hint(self) -> None:
        ids = self.engine.quick_theme_ids()
        total = len(self.engine.themes())
        if total == 0:
            text = "勾选主题参与轮换"
        elif not ids:
            text = "未勾选主题，快捷切换不可用"
        else:
            text = f"已勾选 {len(ids)}/{total} 套参与轮换"
        self.quick_hint.setText(text)
        self.quick_hint.setToolTip("在下方主题列表勾选要参与快捷切换的主题；按快捷键循环切换并保持当前指针大小")

    def _on_theme_check_changed(self, _item: QListWidgetItem) -> None:
        if self._refreshing_themes or self.readonly_ui:
            return
        ids: list[str] = []
        for i in range(self.theme_list.count()):
            it = self.theme_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                ids.append(it.data(Qt.ItemDataRole.UserRole))
        self.engine.set_quick_themes(ids)
        self._refresh_quick_hint()

    def quick_switch_theme(self) -> None:
        """全局快捷键：按当前指针大小切到下一套参与轮换的主题。"""
        if self.readonly_ui:
            return
        if self.engine.is_hidden:
            self.show_status("指针隐藏中，先恢复指针再切换主题", error=True)
            return
        ids = self.engine.quick_theme_ids()
        if not ids:
            self.show_status("没有可切换的主题：请在主题列表勾选参与轮换的主题", error=True)
            return
        nxt = self.engine.next_quick_theme()
        if not nxt:
            return
        px = int(self.engine.config.get("size_px") or self._slider_px())
        px = max(16, min(256, px))
        self._invalidate_builds()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, msg = self.engine.apply_theme(nxt, px)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"切换主题失败：{exc}"
        finally:
            QApplication.restoreOverrideCursor()
        if ok:
            self._sync_slider_to_registry()
        self.refresh_themes(select_id=nxt)
        self._update_toggle_button()
        if ok:
            th = self.engine.theme(nxt) or {}
            pos = ids.index(nxt) + 1 if nxt in ids else 1
            self.show_status(
                f"已切换「{th.get('scheme_name', nxt)}」 · {px} px · 轮换 {pos}/{len(ids)}"
            )
        else:
            self.show_status(msg, error=True)

    def current_theme_id(self) -> str | None:
        it = self.theme_list.currentItem() if hasattr(self, "theme_list") else None
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def current_theme(self) -> dict | None:
        tid = self.current_theme_id()
        return self.engine.theme(tid) if tid else None

    def _on_theme_selected(self, current, _previous) -> None:
        th = self.current_theme()
        if not th:
            return
        tid = th["id"]
        active = self.engine.config.get("active_theme") == tid
        self.theme_name.setText(th["scheme_name"])
        sizes = th.get("sizes") or []
        frames = th.get("frames", 0)
        ms = th.get("frame_ms", 83)
        bits = [
            f"{len(th.get('roles', []))}/17 类",
            (f"{frames} 帧 · {ms * max(frames, 1) / 1000:.1f} 秒循环" if frames else "静态指针"),
            ("尺寸 " + "/".join(str(s) for s in sizes) + " px" if sizes else "尺寸未知"),
        ]
        if th.get("missing"):
            bits.append(f"缺 {len(th['missing'])} 个角色")
        if active:
            bits.append("● 使用中")
        self.theme_meta.setText("   ·   ".join(bits))
        pdir = self.themes_root_path(tid) / "preview"
        paths = sorted(str(p) for p in pdir.glob("*.png")) if pdir.exists() else []
        self.preview.set_frames(paths, ms=ms)
        self._update_badge()

    # ------------------------------------------------------------------ 导入 / 检测
    def on_import(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择指针主题包（可多选）", "", "指针主题包 (*.zip)")
        if paths:
            self._import_zips(paths)

    def _import_zips(self, paths: list[str]) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        last_id, errors = None, []
        for p in paths:
            try:
                th = self.engine.install_zip(p)
                last_id = th["id"]
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{Path(p).name}：{exc}")
        QApplication.restoreOverrideCursor()
        if last_id:
            self._invalidate_builds()
            self.refresh_themes(select_id=last_id)
            ok, msg = self.engine.apply_theme(last_id, self._slider_px())
            self.refresh_themes(select_id=last_id)
            self.show_status(msg if ok else f"已导入，但应用失败：{msg}", error=not ok)
        if errors:
            QMessageBox.warning(self, "部分主题未导入", "\n".join(errors))
        elif not last_id:
            self.show_status("没有可导入的 zip 主题包", error=True)

    def _open_detect_dialog(self, extra_dirs: list[str] | None = None) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if extra_dirs:
                for d in extra_dirs:
                    self.engine.add_scan_dir(d)
            cands = self.engine.detect_local()
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self.show_status(f"检测失败：{exc}", error=True)
            return
        QApplication.restoreOverrideCursor()
        dlg = DetectDialog(self.engine, cands, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        selected = dlg.selected_candidates
        if not selected:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        last_id, errors, count = None, [], 0
        for c in selected:
            try:
                th = self.engine.import_candidate(c)
                last_id = th["id"]
                count += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{c.get('name', '?')}：{exc}")
        QApplication.restoreOverrideCursor()
        if last_id:
            self.refresh_themes(select_id=last_id)
        if errors:
            QMessageBox.warning(self, "部分主题未导入", "\n".join(errors))
        if count:
            self.show_status(f"已导入 {count} 套主题，选中后点「应用所选」")
        elif not errors:
            self.show_status("没有勾选要导入的主题")

    def on_apply(self) -> None:
        tid = self.current_theme_id()
        if not tid:
            self.show_status("还没有可应用的主题，请先导入或检测本机主题", error=True)
            return
        self._invalidate_builds()
        px = self._slider_px()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            cached = self.engine.cached_paths(tid, px)
            if cached:
                ok, msg = self.engine.apply_prepared(tid, px, cached)
            else:
                ok, msg = self.engine.apply_theme(tid, px)
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh_themes(select_id=tid)
        self.show_status(msg, error=not ok)

    def _reapply_saved_on_start(self) -> None:
        """启动后台静默校准：如果配置里有启用中的主题，按已保存尺寸重新写入系统光标。"""
        if self.readonly_ui:
            return
        tid = self.engine.active_theme()
        if not tid or self.engine.is_hidden:
            return
        px = int(self.engine.config.get("size_px") or self._slider_px())
        px = max(16, min(256, px))
        cached = self.engine.cached_paths(tid, px)
        if cached:
            try:
                self.engine.apply_prepared(tid, px, cached)
            except Exception:
                pass
            return
        self._invalidate_builds()
        self._start_build(tid, px)

    def on_restore(self) -> None:
        self._invalidate_builds()
        if self.engine.is_hidden:
            self.engine.restore_cursor()
            self._hide_timer.stop()
        ok, msg = self.engine.restore_default()
        self.refresh_themes(select_active=True)
        self._sync_slider_to_registry()
        self._update_toggle_button()
        self.show_status(msg, error=not ok)

    def on_open_packs_dir(self) -> None:
        try:
            d = self.engine.ensure_packs_dir()
        except OSError as exc:
            self.show_status(f"无法创建主题包文件夹：{exc}", error=True)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(d))):
            self.show_status(f"无法打开文件夹：{d}", error=True)

    def on_delete_theme(self) -> None:
        tid = self.current_theme_id()
        th = self.current_theme()
        if not tid or not th:
            self.show_status("先在列表里选中要删除的主题", error=True)
            return
        name = th.get("scheme_name", tid)
        keep_note = ""
        if th.get("pack"):
            keep_note = f"\n主题包仍保留在主题包文件夹（{th['pack']}），之后可再次导入。"
        ret = QMessageBox.question(
            self, "删除主题",
            f"从 CursorMagic 删除「{name}」？\n\n只从主题库移除条目和尺寸缓存，不会删除主题包或系统文件。{keep_note}\n若它正在使用，会先还原初始指针。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        self._invalidate_builds()
        ok, msg = self.engine.delete_theme(tid)
        self.refresh_themes(select_active=True)
        self._sync_slider_to_registry()
        self._update_toggle_button()
        self.show_status(msg, error=not ok)

    # ------------------------------------------------------------------ 大小
    def _slider_px(self) -> int:
        return SIZE_STEPS[max(0, min(len(SIZE_STEPS) - 1, self.slider.value()))]

    def _update_badge(self) -> None:
        px = self._slider_px()
        th = self.current_theme()
        self.size_value.setText(f"{px} px")
        if th:
            q = self.engine.size_quality(th, px)
            text = {"native": "原生高清", "resample": "高清重采样", "upscale": "低清源放大 · 偏软"}[q]
            warn = q == "upscale"
            sizes = sorted({int(s) for s in (th.get("sizes") or [])})
            if q == "native":
                hint = f"原生档 {px} px：直接取主题内嵌原图，无损。原生档位：" + " / ".join(str(s) for s in sizes)
            elif q == "resample":
                hint = f"{px} px 由主题内置高清帧重采样生成（不是系统插值）。原生档位：" + " / ".join(str(s) for s in sizes)
            else:
                hint = f"该主题原生最大 {max(sizes) if sizes else '?'} px，{px} px 由低清源放大，会偏软。"
            if self.engine.config.get("active_theme") != th.get("id"):
                hint += "（未应用，点「应用所选」生效）"
        else:
            text, warn = "系统指针", False
            hint = "未应用主题时，调整的是系统自带指针档位（拖动后自动生效）。"
        self.badge.setText(text)
        _set_prop(self.badge, "warn", "true" if warn else "false")
        self.size_hint.setText(hint)
        self.scale_bar.set_native((th or {}).get("sizes") or NATIVE_SIZES)

    def _sync_slider_to_registry(self) -> None:
        px = self.engine.current_size()
        idx = max(0, min(len(SIZE_STEPS) - 1, round((px - 32) / 16)))
        self._syncing = True
        self.slider.setValue(idx)
        self._syncing = False
        self._update_badge()

    def _on_slider_changed(self, value: int) -> None:
        self._update_badge()
        if self._syncing or self.readonly_ui:
            return
        self._size_timer.start(220)

    def _invalidate_builds(self) -> None:
        self._build_seq += 1
        self._pending_build = None
        self._size_timer.stop()

    def _apply_size(self) -> None:
        if self.readonly_ui:
            return
        px = self._slider_px()
        tid = self.current_theme_id()
        if not tid:
            ok, msg = self.engine.set_size(px)
            self.show_status(msg, error=not ok)
            self._update_badge()
            return
        if self.engine.active_theme() != tid:
            # 只是给选中的主题预选大小，等点“应用所选”再生效，避免误改当前系统指针
            self.show_status(f"大小已选为 {px} px，点「应用所选」后生效")
            self._update_badge()
            return
        if self._build_worker is not None:
            self._pending_build = (tid, px)
            self._build_seq += 1  # 让正在生成的旧尺寸结果失效，只应用最后一次拖动
            return
        self._start_build(tid, px)

    def _start_build(self, theme_id: str, px: int) -> None:
        if not self.engine.cached_paths(theme_id, px):
            self.show_status(f"正在生成 {px} px 指针…")
        self._build_seq += 1
        seq = self._build_seq
        self._build_target = theme_id
        worker = BuildWorker(self.engine, theme_id, px, seq, self)
        worker.built.connect(self._on_build_done)
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        self._build_worker = worker
        worker.start()

    def _on_build_done(self, seq: int, px: int, ok: bool, err: str, paths) -> None:
        if seq != self._build_seq or self.readonly_ui:
            return
        if not ok:
            self.show_status(f"生成 {px} px 指针失败：{err}", error=True)
            return
        tid = self._build_target
        if not tid or not paths or self.engine.active_theme() != tid:
            return
        ok2, msg = self.engine.apply_prepared(tid, px, paths)
        self.refresh_themes(select_id=tid)
        self.show_status(msg, error=not ok2)

    def _on_worker_finished(self, worker) -> None:
        if worker is not self._build_worker:
            worker.deleteLater()
            return
        self._build_worker = None
        worker.deleteLater()
        if self._pending_build is not None and not self.readonly_ui:
            tid, px = self._pending_build
            self._pending_build = None
            if self.engine.active_theme() == tid:
                self._start_build(tid, px)

    # ------------------------------------------------------------------ 快捷键
    def _register_hotkey(self, combo: str, initial: bool = False) -> bool:
        old = self._hotkey_thread
        thread = HotkeyThread(combo, self._bridge.triggered.emit)
        ok = thread.start_and_wait()
        if not ok:
            err = thread.error or "热键注册失败"
            if old is None:
                self.show_status(f"{err}；仍可用托盘菜单或按钮隐藏指针", error=True)
            return False
        if old is not None:
            old.stop()
        self._hotkey_thread = thread
        self._refresh_hotkey_texts()
        if not initial:
            self.show_status(f"快捷键已更新为 {combo.replace('+', ' + ')}")
        return True

    @staticmethod
    def _normalize_combo(seq: str) -> str:
        return seq.replace("PgUp", "PGUP").replace("PgDown", "PGDOWN").replace("PgDn", "PGDN")

    def on_save_hotkey(self) -> None:
        seq = self.key_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        combo = self._normalize_combo(seq)
        if not combo:
            self.show_status("按下想用的组合键，例如 Ctrl + Alt + H", error=True)
            return
        if self._register_hotkey(combo):
            self.engine.config["hotkey"] = combo
            self.engine.save_config()
        else:
            self.show_status("该快捷键不可用（需要至少一个修饰键，或已被其他程序占用）", error=True)
            self.key_edit.setKeySequence(QKeySequence.fromString(
                self.engine.config.get("hotkey", "Ctrl+Alt+H"), QKeySequence.SequenceFormat.PortableText))

    def _register_quick_hotkey(self, combo: str, initial: bool = False) -> bool:
        old = self._quick_hotkey_thread
        thread = HotkeyThread(combo, self._quick_bridge.triggered.emit)
        ok = thread.start_and_wait()
        if not ok:
            err = thread.error or "热键注册失败"
            if old is None:
                self.show_status(f"主题切换快捷键不可用：{err}（可在界面修改）", error=True)
            return False
        if old is not None:
            old.stop()
        self._quick_hotkey_thread = thread
        self._refresh_hotkey_texts()
        if not initial:
            self.show_status(f"主题切换快捷键已更新为 {combo.replace('+', ' + ')}")
        return True

    def on_save_quick_hotkey(self) -> None:
        seq = self.quick_key_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        combo = self._normalize_combo(seq)
        if not combo:
            self.show_status("按下想用的组合键，例如 Ctrl + Alt + S", error=True)
            return
        if self._register_quick_hotkey(combo):
            self.engine.config["quick_hotkey"] = combo
            self.engine.save_config()
        else:
            self.show_status("该快捷键不可用（需要至少一个修饰键，或已被其他程序占用）", error=True)
            self.quick_key_edit.setKeySequence(QKeySequence.fromString(
                self.engine.config.get("quick_hotkey", "Ctrl+Alt+S"), QKeySequence.SequenceFormat.PortableText))

    # ------------------------------------------------------------------ 隐藏 / 恢复
    def toggle_hide(self) -> None:
        if self.readonly_ui:
            return
        if self.engine.is_hidden:
            self._hide_timer.stop()
            ok, msg = self.engine.restore_cursor()
            self.show_status(msg, error=not ok)
        else:
            ok, msg = self.engine.hide_cursor()
            if ok:
                self._hide_timer.start()
            self.show_status(msg, error=not ok)
        self._update_toggle_button()

    def _poll_hidden(self) -> None:
        reason = self.engine.poll_hider()
        if not reason:
            return
        self._hide_timer.stop()
        self._update_toggle_button()
        secs = int(self.engine.config.get("hide_timeout_ms", 10000) / 1000)
        text = {
            "timeout": f"已自动恢复指针（{secs} 秒超时）",
            "move": "已自动恢复指针（检测到鼠标移动）",
            "click": "已自动恢复指针（检测到鼠标点击）",
        }.get(reason, "指针已恢复")
        self.show_status(text)

    # ------------------------------------------------------------------ 托盘
    def _init_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if self.readonly_ui or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(make_app_icon(64), self)
        tray.setToolTip(f"CursorMagic V{__version__} · 鼠标指针工具箱")
        menu = QMenu()
        act_open = QAction("打开 CursorMagic", self)
        act_open.triggered.connect(self.show_window)
        self.act_hide = QAction("隐藏 / 恢复指针", self)
        self.act_hide.triggered.connect(self.toggle_hide)
        self.act_quick = QAction("快捷切换主题", self)
        self.act_quick.triggered.connect(self.quick_switch_theme)
        act_restore = QAction("还原初始指针", self)
        act_restore.triggered.connect(self.on_restore)
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_open)
        menu.addSeparator()
        menu.addAction(self.act_hide)
        menu.addAction(self.act_quick)
        menu.addAction(act_restore)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray
        self._refresh_hotkey_texts()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def refresh_state(self) -> None:
        self._sync_slider_to_registry()
        self._update_toggle_button()
        self._refresh_autostart()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.readonly_ui or self._quit_requested or self.tray is None:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_tip_shown:
            self._tray_tip_shown = True
            combo = self.engine.config.get("hotkey", "Ctrl+Alt+H").replace("+", " + ")
            q_combo = self.engine.config.get("quick_hotkey", "Ctrl+Alt+S").replace("+", " + ")
            self.tray.showMessage(
                "CursorMagic 仍在托盘运行",
                f"按 {combo} 隐藏指针，按 {q_combo} 快捷切换主题；右键托盘图标可退出。",
                QSystemTrayIcon.MessageIcon.Information, 3000,
            )

    def shutdown(self) -> None:
        """退出前收尾：停止计时器、恢复指针和热键、等待后台生成结束。可重复调用。"""
        try:
            self._invalidate_builds()
            self._hide_timer.stop()
            self._size_timer.stop()
            if self.engine.is_hidden:
                self.engine.restore_cursor()
            if self._hotkey_thread is not None:
                self._hotkey_thread.stop()
                self._hotkey_thread = None
            if self._quick_hotkey_thread is not None:
                self._quick_hotkey_thread.stop()
                self._quick_hotkey_thread = None
            w = self._build_worker
            if w is not None and w.isRunning():
                w.wait(4000)
            if self.tray is not None:
                self.tray.hide()
        except Exception:
            pass

    def quit_app(self) -> None:
        self._quit_requested = True
        self.shutdown()
        QApplication.instance().quit()
