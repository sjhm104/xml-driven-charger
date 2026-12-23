"""macOS 风格界面主题（纯 QSS + 运行时绘制的小图标，不依赖外部资源文件）。"""

from __future__ import annotations

from pathlib import Path
import tempfile

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QApplication, QWidget

# 苹果浅色体系常用色
BG_WINDOW = "#F5F5F7"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#E4E4E9"
TEXT_PRIMARY = "#1D1D1F"
TEXT_SECONDARY = "#6E6E73"
ACCENT = "#007AFF"
RED = "#D70015"
BLUE_TX = "#007AFF"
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


def _draw_check(painter: QPainter) -> None:
    pen = QPen(QColor("#FFFFFF"), 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(
        QPolygonF([QPointF(4.0, 8.4), QPointF(6.9, 11.3), QPointF(12.2, 4.8)])
    )


def _draw_chevron(points: list[tuple[float, float]], color: str = "#6E6E73") -> None:
    def _inner(painter: QPainter) -> None:
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))

    return _inner


def ensure_theme_assets() -> dict[str, str]:
    """把勾选/箭头小图标写到临时目录，返回正斜杠路径供 QSS 使用。"""
    root = Path(tempfile.gettempdir()) / "chargersim_macos_ui"
    root.mkdir(parents=True, exist_ok=True)

    assets = {
        "check": _pixmap(16, 16, _draw_check),
        "chevron_down": _pixmap(
            16,
            16,
            _draw_chevron([(5.0, 6.5), (8.0, 9.5), (11.0, 6.5)]),
        ),
        "chevron_up": _pixmap(
            16,
            16,
            _draw_chevron([(5.0, 9.5), (8.0, 6.5), (11.0, 9.5)]),
        ),
        "spin_up": _pixmap(
            10,
            10,
            _draw_chevron([(3.0, 6.0), (5.0, 4.0), (7.0, 6.0)]),
        ),
        "spin_down": _pixmap(
            10,
            10,
            _draw_chevron([(3.0, 4.0), (5.0, 6.0), (7.0, 4.0)]),
        ),
    }
    paths: dict[str, str] = {}
    for name, pm in assets.items():
        target = root / f"{name}.png"
        pm.save(str(target), "PNG")
        paths[name] = target.as_posix()
    return paths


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


def build_stylesheet(paths: dict[str, str]) -> str:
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
    font-size: 8pt;
}}
QLabel#groupTitle {{
    font-size: 14pt;
    font-weight: 600;
    color: {TEXT_PRIMARY};
}}
QLabel#xmlNameLabel {{
    background-color: #F2F2F7;
    color: #3A3A3C;
    border-radius: 6px;
    padding: 4px 10px;
}}
QLabel#yxStateBadge {{
    font-size: 8pt;
    padding: 1px 5px;
    border-radius: 4px;
}}
QLabel#warningBox {{
    color: {AMBER};
    background-color: #FFF8EB;
    border: 1px solid #F3D9A4;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 8pt;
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
QPushButton[accent="link"] {{
    background-color: transparent;
    border: none;
    color: {ACCENT};
    padding: 2px 6px;
    min-height: 20px;
}}
QPushButton[accent="link"]:hover {{
    color: #0062CC;
    background-color: #EEF5FF;
}}
QPushButton[accent="link"]:pressed {{
    color: #0055B3;
    background-color: #E0EEFF;
}}
QPushButton[accent="link"]:disabled {{
    color: #B8D8FF;
    background-color: transparent;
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
    image: url({paths['chevron_down']});
    width: 16px;
    height: 16px;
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
    image: url({paths['spin_up']});
    width: 10px;
    height: 10px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({paths['spin_down']});
    width: 10px;
    height: 10px;
}}

QCheckBox {{
    spacing: 7px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid #C7C7CC;
    background-color: #FFFFFF;
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    image: url({paths['check']});
}}
QCheckBox::indicator:disabled {{
    background-color: #F2F2F7;
    border-color: #E4E4E9;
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
    background-color: #F0F0F5;
}}
QListWidget::item:selected {{
    background-color: {ACCENT};
    color: #FFFFFF;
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
    padding: 4px 6px;
    border: none;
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
    color: {TEXT_SECONDARY};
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

    app.setStyle("Fusion")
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
    app.setPalette(palette)

    app.setStyleSheet(build_stylesheet(ensure_theme_assets()))
