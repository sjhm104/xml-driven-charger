"""参数配置对话框公共基类：搜索 + 遥测/定值等标签页 + 名称/系数/配置值表。"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


@dataclass
class ParamRow:
    key: str
    name: str
    value_item: QTableWidgetItem
    table: QTableWidget
    row: int
    data: Any = None


class ParamTableDialog(QDialog):
    """带标签页的参数表对话框；子类只需加载行并实现 on_accept()。"""

    def __init__(
        self,
        parent,
        title: str,
        tip_text: str,
        tabs: list[tuple[str, str, str]],
        *,
        with_clear_button: bool = False,
        buttons_hint: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 600)
        self._rows: list[ParamRow] = []

        layout = QVBoxLayout(self)
        tip = QLabel(tip_text)
        tip.setObjectName("secondaryLabel")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("参数名称")
        self.search_edit.setClearButtonEnabled(True)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        self.tab_widget = QTabWidget()
        self.tables: dict[str, QTableWidget] = {}
        for index, (key, label, tooltip) in enumerate(tabs):
            table = self._make_table(tooltip)
            self.tables[key] = table
            self.tab_widget.addTab(table, label)
            self.tab_widget.setTabToolTip(index, tooltip)
        self.table = next(iter(self.tables.values()))
        layout.addWidget(self.tab_widget, 1)

        self.empty_label = QLabel("")
        self.empty_label.setObjectName("secondaryLabel")
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

        buttons = QHBoxLayout()
        if buttons_hint:
            buttons.addWidget(QLabel(buttons_hint))
        buttons.addStretch(1)
        self.clear_btn: QPushButton | None = None
        if with_clear_button:
            self.clear_btn = QPushButton("恢复默认")
            buttons.addWidget(self.clear_btn)
        self.cancel_btn = QPushButton("取消")
        self.ok_btn = QPushButton("确定")
        self.ok_btn.setProperty("accent", "primary")
        self.ok_btn.setDefault(True)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.ok_btn)
        layout.addLayout(buttons)

        self.search_edit.textChanged.connect(self._apply_filter)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)
        if self.clear_btn is not None:
            self.clear_btn.clicked.connect(self.on_clear)

    @staticmethod
    def _make_table(coef_tooltip: str) -> QTableWidget:
        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(["名称", "系数", "配置值"])
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(1, 90)
        table.setColumnWidth(2, 150)
        coef_header = table.horizontalHeaderItem(1)
        if coef_header is not None:
            coef_header.setToolTip(coef_tooltip)
        return table

    def clear_rows(self) -> None:
        self._rows.clear()
        for table in self.tables.values():
            table.setRowCount(0)

    def add_row(
        self,
        tab_key: str,
        key: str,
        name: str,
        coefficient: str,
        value_text: str = "",
        *,
        value_tooltip: str = "",
        coef_tooltip: str = "",
        data: Any = None,
    ) -> ParamRow:
        table = self.tables[tab_key]
        row = table.rowCount()
        table.insertRow(row)

        name_item = QTableWidgetItem(name)
        name_item.setFlags(
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        )
        table.setItem(row, 0, name_item)

        coef_item = QTableWidgetItem(coefficient)
        coef_item.setFlags(
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        )
        coef_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if coef_tooltip:
            coef_item.setToolTip(coef_tooltip)
        table.setItem(row, 1, coef_item)

        value_item = QTableWidgetItem(value_text)
        if value_tooltip:
            value_item.setToolTip(value_tooltip)
        table.setItem(row, 2, value_item)

        entry = ParamRow(
            key=key,
            name=name,
            value_item=value_item,
            table=table,
            row=row,
            data=data,
        )
        self._rows.append(entry)
        return entry

    def set_empty_text(self, text: str) -> None:
        self.empty_label.setText(text)
        self.empty_label.setVisible(bool(text))

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for entry in self._rows:
            entry.table.setRowHidden(
                entry.row,
                bool(query) and query not in entry.name.lower(),
            )

    def parse_number(self, text: str, label: str) -> float | None:
        try:
            value = float(text)
        except ValueError:
            QMessageBox.warning(
                self,
                "参数错误",
                f"{label} 的配置值不是有效数字：{text}",
            )
            return None
        if not math.isfinite(value):
            QMessageBox.warning(
                self,
                "参数错误",
                f"{label} 的配置值必须是有限数字",
            )
            return None
        return value

    # 子类钩子
    def on_clear(self) -> None:
        pass

    def on_accept(self) -> bool:
        return True

    def _accept(self) -> None:
        if self.on_accept():
            super().accept()
