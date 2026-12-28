"""macOS 风格界面主题（纯 QSS + 运行时绘制的小图标，不依赖外部资源文件）。"""

from __future__ import annotations

from pathlib import Path
import struct
import tempfile

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QProxyStyle,
    QSizePolicy,
    QStyle,
    QStyleFactory,
    QWidget,
)

# 苹果浅色体系常用色
BG_WINDOW = "#F5F5F7"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#E4E4E9"
TEXT_PRIMARY = "#1D1D1F"
TEXT_SECONDARY = "#3A3A3C"
ACCENT = "#007AFF"
RED = "#D70015"
BLUE_TX = "#0062CC"
GREEN = "#248A3D"
AMBER = "#B25000"

MONO_FAMILIES = [
    "SF Mono",
    "JetBrains Mono",
    "Cascadia Mono",
    "Consolas",
    "monospace",
]


def mono_font(point_size: int = 9) -> QFont:
    font = QFont()
    font.setFamilies(MONO_FAMILIES)
    font.setPointSize(point_size)
    return font


def repolish(widget: QWidget) -> None:
    """动态属性（如 accent）改变后刷新 QSS。"""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def field_label(text: str) -> QLabel:
    """表单标签固定宽度，不被拉伸撑出文字与输入框之间的大空隙。"""
    label = QLabel(text)
    label.setSizePolicy(
        QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred
    )
    return label


def _pixmap(width: int, height: int, draw, dpr: float = 1.0) -> QPixmap:
    pm = QPixmap(int(round(width * dpr)), int(round(height * dpr)))
    pm.fill(Qt.GlobalColor.transparent)
    if dpr != 1.0:
        pm.setDevicePixelRatio(dpr)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw(painter)
    painter.end()
    return pm


class MacVectorStyle(QProxyStyle):
    """矢量绘制勾选框和上下/下拉箭头，保证 100%~200% DPI 下都清晰居中。"""

    def drawPrimitive(self, element, option, painter, widget=None) -> None:
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            self._draw_check_box(option, painter)
            return
        super().drawPrimitive(element, option, painter, widget)

    @staticmethod
    def _draw_check_box(option, painter: QPainter) -> None:
        r = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        checked = bool(option.state & QStyle.StateFlag.State_On)
        partial = bool(option.state & QStyle.StateFlag.State_NoChange)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg = QColor(ACCENT) if checked else QColor("#FFFFFF")
        border_color = QColor(ACCENT) if checked else QColor("#B8B8C0")
        if hover and not checked and enabled:
            border_color = QColor(ACCENT)
        if not enabled:
            bg = QColor("#DCEBFF") if checked else QColor("#F2F2F7")
            border_color = QColor("#A9CFF8") if checked else QColor("#E4E4E9")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(bg)
        painter.setPen(QPen(border_color, 1.0))
        radius = r.width() * 0.25
        painter.drawRoundedRect(r, radius, radius)

        pen = QPen(QColor("#FFFFFF" if enabled else "#7A7A82"), max(1.6, r.width() * 0.13))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        if partial:
            painter.drawLine(
                QPointF(r.left() + r.width() * 0.26, r.center().y()),
                QPointF(r.right() - r.width() * 0.26, r.center().y()),
            )
        elif checked:
            path = QPainterPath()
            path.moveTo(r.left() + r.width() * 0.24, r.top() + r.height() * 0.52)
            path.lineTo(r.left() + r.width() * 0.44, r.top() + r.height() * 0.72)
            path.lineTo(r.left() + r.width() * 0.77, r.top() + r.height() * 0.28)
            painter.drawPath(path)
        painter.restore()

    def pixelMetric(self, metric, option=None, widget=None) -> int:
        if metric in (
            QStyle.PixelMetric.PM_IndicatorWidth,
            QStyle.PixelMetric.PM_IndicatorHeight,
        ):
            return 16
        return super().pixelMetric(metric, option, widget)


class MacComboBox(QComboBox):
    """下拉弹窗固定在输入框正下方；下方空间不足时翻到输入框上方。

    Qt 应用 QSS 后会把非可编辑 QComboBox 的弹窗变成菜单式并覆盖输入框，
    这里在 showPopup 后重新定位弹窗容器。
    """

    def showPopup(self) -> None:
        super().showPopup()
        container = self.view().window()
        if container is None or not container.isVisible():
            return
        combo_top_left = self.mapToGlobal(QPoint(0, 0))
        combo_bottom_left = self.mapToGlobal(QPoint(0, self.height()))
        target_y = combo_bottom_left.y()
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            if target_y + container.height() > available.bottom() + 1:
                above_y = combo_top_left.y() - container.height()
                if above_y >= available.top():
                    target_y = above_y
        current = container.mapToGlobal(QPoint(0, 0))
        if (
            abs(current.x() - combo_bottom_left.x()) > 1
            or abs(current.y() - target_y) > 1
        ):
            container.move(combo_bottom_left.x(), target_y)


def _draw_app_icon(painter: QPainter, size: int) -> None:
    """蓝底圆角方块 + 白色电池 + 蓝色闪电，纯矢量不依赖字体。"""
    s = float(size)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)

    grad = QLinearGradient(0.0, 0.0, s, s)
    grad.setColorAt(0.0, QColor("#2D90FF"))
    grad.setColorAt(1.0, QColor("#0066DE"))
    painter.setBrush(grad)
    painter.drawRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)

    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(QRectF(s * 0.38, s * 0.14, s * 0.24, s * 0.08), s * 0.02, s * 0.02)
    painter.drawRoundedRect(QRectF(s * 0.27, s * 0.23, s * 0.46, s * 0.62), s * 0.08, s * 0.08)

    bolt = QPolygonF(
        [
            QPointF(s * 0.54, s * 0.30),
            QPointF(s * 0.39, s * 0.55),
            QPointF(s * 0.49, s * 0.55),
            QPointF(s * 0.45, s * 0.76),
            QPointF(s * 0.61, s * 0.49),
            QPointF(s * 0.51, s * 0.49),
        ]
    )
    painter.setBrush(QColor(ACCENT))
    painter.drawPolygon(bolt)
    painter.restore()


def _render_icon_image(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    _draw_app_icon(painter, size)
    painter.end()
    return img


def build_window_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(_render_icon_image(size)))
    return icon


def ensure_app_icon() -> str:
    """生成标准未压缩 32 位多尺寸 ICO（16~256），返回文件路径供打包/窗口使用。"""
    target = Path(tempfile.gettempdir()) / "chargersim_icon.ico"
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images_data: list[bytes] = []
    for size in sizes:
        img = _render_icon_image(size).convertToFormat(QImage.Format.Format_RGBA8888)
        bits = memoryview(img.constBits()) if hasattr(img, "constBits") else bytes(img.bits())
        raw = bytes(bits)[: size * size * 4]
        bgra = bytearray()
        # Windows ICO 像素自底向上存储，顺序 BGRA
        for y in range(size - 1, -1, -1):
            row = raw[y * size * 4 : (y + 1) * size * 4]
            for x in range(size):
                r, g, b, a = row[x * 4 : x * 4 + 4]
                bgra.extend((b, g, r, a))
        and_stride = ((size + 31) // 32) * 4
        and_mask = b"\x00" * (and_stride * size)
        bih = struct.pack(
            "<IiiHHIIiiII",
            40,
            size,
            size * 2,
            1,
            32,
            0,
            len(bgra),
            0,
            0,
            0,
            0,
        )
        images_data.append(bih + bytes(bgra) + and_mask)

    header_size = 6 + 16 * len(sizes)
    offset = header_size
    out = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    for size, data in zip(sizes, images_data):
        w = 0 if size >= 256 else size
        out.extend(struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    for data in images_data:
        out.extend(data)

    target.write_bytes(bytes(out))
    return str(target)


def ensure_arrow_assets() -> dict[str, str]:
    """生成 64x64 超采样下拉箭头 PNG，QSS 缩放到子控件后任意 DPI 都清晰。"""
    root = Path(tempfile.gettempdir()) / "chargersim_ui_v2"
    root.mkdir(parents=True, exist_ok=True)

    def chevron(name: str, up: bool) -> str:
        img = QImage(64, 64, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#3A3A3C"), 10.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        pts = (
            [(14, 40), (32, 22), (50, 40)]
            if up
            else [(14, 24), (32, 42), (50, 24)]
        )
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.end()
        target = root / f"{name}.png"
        img.save(str(target), "PNG")
        return target.as_posix()

    return {
        "arrow_down": chevron("arrow_down", up=False),
        "arrow_up": chevron("arrow_up", up=True),
    }


def category_icons() -> dict[str, QIcon]:
    """左侧四个分类的彩色小图标。"""

    def yc(p: QPainter) -> None:
        pen = QPen(QColor(ACCENT), 1.9)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(
            QPolygonF(
                [
                    QPointF(2.2, 9.5),
                    QPointF(5.4, 9.5),
                    QPointF(7.4, 3.8),
                    QPointF(10.6, 14.2),
                    QPointF(12.6, 8.2),
                    QPointF(15.8, 8.2),
                ]
            )
        )

    def yx(p: QPainter) -> None:
        color = QColor("#28A745")
        p.setPen(QPen(color, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(2.0, 4.8, 14.0, 8.4), 4.2, 4.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(12.0, 9.0), 2.6, 2.6)

    def yk(p: QPainter) -> None:
        color = QColor("#AF52DE")
        p.setPen(QPen(color, 1.7))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(9.0, 9.0), 5.4, 5.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(9.0, 9.0), 2.0, 2.0)

    def fix(p: QPainter) -> None:
        color = QColor("#FF9F0A")
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for y in (4.5, 9.0, 13.5):
            p.drawLine(QPointF(2.5, y), QPointF(15.5, y))
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(color, 1.7))
        for x, y in ((6.0, 4.5), (12.0, 9.0), (5.0, 13.5)):
            p.drawEllipse(QPointF(x, y), 2.0, 2.0)

    return {
        "YC": QIcon(_pixmap(18, 18, yc, dpr=2.0)),
        "YX": QIcon(_pixmap(18, 18, yx, dpr=2.0)),
        "YK": QIcon(_pixmap(18, 18, yk, dpr=2.0)),
        "FIX": QIcon(_pixmap(18, 18, fix, dpr=2.0)),
    }


def build_stylesheet() -> str:
    arrows = ensure_arrow_assets()
    return f"""
* {{
    font-family: "SF Pro Text", "PingFang SC", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 9pt;
    color: {TEXT_PRIMARY};
}}

QMainWindow, QDialog, QMessageBox {{
    background-color: {BG_WINDOW};
}}

QMenuBar {{
    background-color: {BG_WINDOW};
    border-bottom: 1px solid #E6E6EB;
    padding: 2px 6px;
    spacing: 2px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
    border-radius: 5px;
}}
QMenuBar::item:selected {{
    background-color: #E6E6EB;
}}
QMenuBar::item:pressed {{
    background-color: {ACCENT};
    color: #FFFFFF;
}}
QMenu {{
    background-color: #FFFFFF;
    border: 1px solid #DCDCE2;
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 26px 6px 12px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background-color: {ACCENT};
    color: #FFFFFF;
}}
QMenu::item:disabled {{
    color: #AEAEB2;
}}
QMenu::separator {{
    height: 1px;
    background: #ECECF0;
    margin: 4px 8px;
}}

QFrame#headerCard, QFrame#sideCard, QFrame#detailCard {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_CARD};
    border-radius: 12px;
}}
QGroupBox {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_CARD};
    border-radius: 10px;
    margin-top: 12px;
    padding: 16px 10px 10px 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    top: 1px;
    padding: 0 4px;
    font-weight: 600;
}}

QLabel {{
    background: transparent;
}}
QLabel#sectionTitle {{
    font-weight: 600;
    font-size: 9.5pt;
    color: {TEXT_PRIMARY};
}}
QLabel#secondaryLabel, QLabel#hintLabel {{
    color: {TEXT_SECONDARY};
}}
QLabel#hintLabel {{
    font-size: 9pt;
}}
QLabel#groupTitle {{
    font-size: 14pt;
    font-weight: 600;
    color: {TEXT_PRIMARY};
}}
QLabel#xmlNameLabel {{
    background-color: #F0F0F4;
    color: #1D1D1F;
    border-radius: 6px;
    padding: 4px 10px;
}}
QLabel#yxStateBadge {{
    font-size: 9pt;
    padding: 1px 5px;
    border-radius: 4px;
}}
QLabel#warningBox {{
    color: #9A4500;
    background-color: #FFF8EB;
    border: 1px solid #F3D9A4;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 9pt;
}}
QLabel#xmlWarningPlain {{
    color: {AMBER};
}}

QPushButton {{
    background-color: #FFFFFF;
    border: 1px solid #D2D2D7;
    border-radius: 6px;
    padding: 4px 12px;
    min-height: 22px;
}}
QPushButton:hover {{
    background-color: #F5F5F7;
    border-color: #C7C7CC;
}}
QPushButton:pressed {{
    background-color: #E8E8ED;
}}
QPushButton:disabled {{
    color: #AEAEB2;
    background-color: #F7F7F8;
    border-color: #E8E8EC;
}}
QPushButton[accent="primary"] {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton[accent="primary"]:hover {{
    background-color: #1A86FF;
    border-color: #1A86FF;
}}
QPushButton[accent="primary"]:pressed {{
    background-color: #0062CC;
    border-color: #0062CC;
}}
QPushButton[accent="primary"]:disabled {{
    background-color: #A8D0FF;
    border-color: #A8D0FF;
    color: #F5F9FF;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: #FFFFFF;
    border: 1px solid #D2D2D7;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    background-color: #F5F5F7;
    color: #AEAEB2;
    border-color: #E4E4E9;
}}
QLineEdit {{
    padding-right: 6px;
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: none;
}}
QComboBox::down-arrow {{
    image: url({arrows['arrow_down']});
    width: 14px;
    height: 14px;
}}
QComboBox QAbstractItemView {{
    background-color: #FFFFFF;
    border: 1px solid #DCDCE2;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    min-height: 24px;
    padding: 4px 8px;
    border-radius: 5px;
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 22px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border: none;
    background: transparent;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border: none;
    background: transparent;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({arrows['arrow_up']});
    width: 11px;
    height: 11px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({arrows['arrow_down']});
    width: 11px;
    height: 11px;
}}

QCheckBox {{
    spacing: 8px;
    background: transparent;
}}

QListWidget {{
    background: transparent;
    border: none;
    outline: none;
    padding: 0px;
}}
QListWidget::item {{
    border-radius: 7px;
    padding: 7px 10px;
    margin: 1px 0px;
    color: {TEXT_PRIMARY};
}}
QListWidget::item:hover {{
    background-color: #F2F2F6;
}}
QListWidget::item:selected {{
    background-color: #E7E7ED;
    color: {TEXT_PRIMARY};
    font-weight: 600;
}}

QTableWidget {{
    background-color: #FFFFFF;
    alternate-background-color: #FAFAFC;
    border: 1px solid #ECECF1;
    border-radius: 8px;
    gridline-color: #F0F0F4;
    selection-background-color: #E6F0FF;
    selection-color: {TEXT_PRIMARY};
    outline: none;
}}
QTableWidget::item {{
    border: none;
}}
QTableWidget QLineEdit {{
    min-height: 0px;
    padding: 2px 6px;
    border: 1px solid {ACCENT};
    border-radius: 3px;
    background-color: #FFFFFF;
}}
QTableWidget::item:selected {{
    background-color: #E6F0FF;
    color: {TEXT_PRIMARY};
}}
QHeaderView::section {{
    background-color: #F7F7FA;
    color: {TEXT_SECONDARY};
    font-weight: 600;
    border: none;
    border-bottom: 1px solid #E8E8EE;
    padding: 7px 6px;
}}
QHeaderView::section:first {{
    border-top-left-radius: 7px;
}}
QHeaderView::section:last {{
    border-top-right-radius: 7px;
}}
QTableCornerButton::section {{
    background-color: #F7F7FA;
    border: none;
    border-bottom: 1px solid #E8E8EE;
}}

QTabWidget::pane {{
    background-color: #FFFFFF;
    border: 1px solid {BORDER_CARD};
    border-radius: 10px;
    top: 4px;
}}
QTabBar::tab {{
    background: #ECECF1;
    color: #1D1D1F;
    padding: 5px 14px;
    margin-right: 4px;
    border-radius: 6px;
}}
QTabBar::tab:hover {{
    background: #E2E2E8;
    color: {TEXT_PRIMARY};
}}
QTabBar::tab:selected {{
    background: {ACCENT};
    color: #FFFFFF;
    font-weight: 600;
}}

QPlainTextEdit {{
    background-color: #FFFFFF;
    border: 1px solid #ECECF1;
    border-radius: 8px;
    padding: 6px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}

QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 1px;
}}
QScrollBar::handle:vertical {{
    background-color: #C7C7CC;
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: #AEAEB2;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 1px;
}}
QScrollBar::handle:horizontal {{
    background-color: #C7C7CC;
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: #AEAEB2;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QSplitter::handle {{
    background-color: transparent;
}}
QSplitter::handle:horizontal {{
    width: 8px;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}
QSplitter::handle:hover {{
    background-color: #E4E4E9;
}}

QStatusBar {{
    background-color: {BG_WINDOW};
    border-top: 1px solid #E4E4E9;
    color: {TEXT_SECONDARY};
    padding: 2px 6px;
}}
QStatusBar::item {{
    border: none;
}}

QToolTip {{
    background-color: #FFFFFF;
    color: {TEXT_PRIMARY};
    border: 1px solid #D2D2D7;
    border-radius: 6px;
    padding: 5px 8px;
}}

QMessageBox QPushButton {{
    min-width: 78px;
}}
"""


def apply_macos_theme(app: QApplication | None = None) -> None:
    if app is None:
        app = QApplication.instance()
    if app is None:
        return

    # 先安装矢量绘制的基础样式，再挂 QSS（QSS 不写 indicator 位图规则），
    # 使勾选框与箭头在不同 DPI 缩放下始终走矢量路径绘制。
    base_style = QStyleFactory.create("Fusion")
    proxy_style = MacVectorStyle(base_style)
    proxy_style.setParent(app)
    app.setStyle(proxy_style)
    app.setWindowIcon(build_window_icon())
    font = QFont()
    font.setFamilies(
        [
            "SF Pro Text",
            "PingFang SC",
            "Microsoft YaHei UI",
            "Segoe UI",
            "sans-serif",
        ]
    )
    font.setPointSize(9)
    app.setFont(font)

    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG_WINDOW))
    palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#FAFAFC"))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#5A5A60"))
    app.setPalette(palette)

    app.setStyleSheet(build_stylesheet())
