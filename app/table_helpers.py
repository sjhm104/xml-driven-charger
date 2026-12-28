"""点表 QTableWidget 样式/列宽辅助。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)


def make_item(text: str, editable: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def style_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    header = table.horizontalHeader()
    header.setStretchLastSection(True)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setMinimumSectionSize(56)
    if len(headers) == 9:
        widths = [80, 150, 56, 52, 110, 80, 60, 80]
    elif len(headers) == 7:
        widths = [80, 220, 68, 68, 112, 104]
    elif len(headers) == 6 and headers[3] == "最后结果":
        # Modbus 遥控 6 列：不能与 6 列遥信共用“字节/位”那套窄宽度
        widths = [90, 230, 80, 112, 104]
    elif len(headers) == 6:
        widths = [80, 180, 60, 56, 80]
    elif len(headers) == 4:
        widths = [90, 220, 70]
    else:
        widths = []
    metrics = header.fontMetrics()
    for index in range(len(headers)):
        base_width = widths[index] if index < len(widths) else 90
        label = headers[index]
        min_width = metrics.horizontalAdvance(label) + 28
        table.setColumnWidth(index, max(base_width, min_width))


def fit_yk_columns(table: QTableWidget) -> None:
    """遥控表非末尾列只放大不缩小，确保表头/名称/结果/时间完整显示。"""
    header = table.horizontalHeader()
    metrics = header.fontMetrics()
    for col in range(table.columnCount() - 1):
        hdr_item = table.horizontalHeaderItem(col)
        label = hdr_item.text() if hdr_item else ""
        needed = max(metrics.horizontalAdvance(label) + 28, 60)
        for row in range(table.rowCount()):
            item = table.item(row, col)
            if (
                item is None
                or not item.text()
                or table.rowSpan(row, col) > 1
            ):
                continue
            item_need = (
                QFontMetrics(item.font()).horizontalAdvance(item.text()) + 26
            )
            needed = max(needed, item_need)
        if label == "最后结果":
            needed = max(needed, 120)
        elif label in ("最后时间", "功能码", "子类型"):
            needed = max(needed, 80)
        table.setColumnWidth(col, max(table.columnWidth(col), needed))
