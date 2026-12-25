"""Modbus 参数对话框：按遥测/定值寄存器设置手动值。"""

from __future__ import annotations

import math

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
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.modbus_model import ModbusModel, ModbusRegister


class ModbusConfigDialog(QDialog):
    def __init__(self, parent, model: ModbusModel) -> None:
        super().__init__(parent)
        self.setWindowTitle("Modbus 参数")
        self.resize(620, 560)
        self._model = model
        self._rows: list[tuple[ModbusRegister, float, QTableWidgetItem]] = []
        self.changed: list[ModbusRegister] = []

        layout = QVBoxLayout(self)
        tip = QLabel(
            "修改后的值作为手动覆盖；点“恢复模型值”可重新由电池模型驱动。"
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("名称 / 地址")
        self.search_edit.setClearButtonEnabled(True)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["名称", "配置值"])
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 170)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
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

        self._populate()
        self._load()

    def _populate(self) -> None:
        for reg in self._model.all_registers():
            if reg.category not in ("遥测", "定值"):
                continue
            if not reg.can_read and not reg.can_write:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = f"0x{reg.address:04X}  {reg.name}"
            name_item = QTableWidgetItem(name)
            name_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )
            value_item = QTableWidgetItem("")
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, value_item)
            self._rows.append((reg, reg.engineering, value_item))

    def _load(self) -> None:
        for index, (reg, _original, item) in enumerate(self._rows):
            value = reg.engineering
            item.setText(f"{value:g}")
            self._rows[index] = (reg, value, item)

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for row, (reg, _original, _item) in enumerate(self._rows):
            haystack = f"{reg.name} 0x{reg.address:04X}".lower()
            self.table.setRowHidden(row, bool(query) and query not in haystack)

    def _accept(self) -> None:
        changed: list[ModbusRegister] = []
        for reg, original, item in self._rows:
            text = item.text().strip()
            if not text:
                continue
            try:
                value = float(text)
            except ValueError:
                QMessageBox.warning(
                    self,
                    "参数错误",
                    f"{reg.name or hex(reg.address)} 的配置值不是有效数字：{text}",
                )
                return
            if not math.isfinite(value):
                QMessageBox.warning(
                    self,
                    "参数错误",
                    f"{reg.name or hex(reg.address)} 的配置值必须是有限数字",
                )
                return
            if abs(value - original) < 1e-9:
                continue
            if reg.address == 0x5001 and not 1 <= int(round(value)) <= 247:
                QMessageBox.warning(
                    self, "参数错误", "从站地址必须在 1–247 之间"
                )
                return
            try:
                reg.set_engineering(value)
            except ValueError as exc:
                QMessageBox.warning(self, "参数错误", str(exc))
                return
            if not 0 <= reg.value <= 0xFFFF:
                QMessageBox.warning(
                    self, "参数错误", f"{reg.name} 超出 16 位范围"
                )
                return
            reg.manual = True
            changed.append(reg)

        self.changed = changed
        super().accept()
