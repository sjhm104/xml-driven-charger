"""Modbus 参数对话框：按遥测/定值分开显示寄存器（名称 + 系数 + 配置值）。"""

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
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.modbus_model import ModbusModel, ModbusRegister


class ModbusConfigDialog(QDialog):
    def __init__(self, parent, model: ModbusModel) -> None:
        super().__init__(parent)
        self.setWindowTitle("Modbus 参数")
        self.resize(720, 600)
        self._model = model
        # (寄存器, 原始配置值, 配置值控件, 所在表格, 行号)
        self._rows: list[
            tuple[ModbusRegister, float, QTableWidgetItem, QTableWidget, int]
        ] = []
        self.changed: list[ModbusRegister] = []

        layout = QVBoxLayout(self)
        tip = QLabel(
            "配置值按工程值填写，原始寄存器值 = 配置值 ÷ 系数；"
            "Modbus 遥测与定值系数均在转发时处理（规格/转发表系数）。"
            "修改后作为手动覆盖。"
        )
        tip.setObjectName("secondaryLabel")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("名称 / 地址")
        self.search_edit.setClearButtonEnabled(True)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        self.tab_widget = QTabWidget()
        self.tables: dict[str, QTableWidget] = {
            "遥测": self._make_table(
                "Modbus 遥测系数在转发时处理：原始寄存器值 = 配置值 ÷ 系数"
            ),
            "定值": self._make_table(
                "Modbus 定值系数在转发时处理（规格/转发表系数）："
                "原始寄存器值 = 配置值 ÷ 系数"
            ),
        }
        self.tab_widget.addTab(self.tables["遥测"], "遥测")
        self.tab_widget.addTab(self.tables["定值"], "定值")
        self.tab_widget.setTabToolTip(0, "Modbus 遥测系数在转发时处理")
        self.tab_widget.setTabToolTip(1, "Modbus 定值系数在转发时处理")
        # 兼容旧引用，默认指向遥测表
        self.table = self.tables["遥测"]
        layout.addWidget(self.tab_widget, 1)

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

    def _make_table(self, coef_tooltip: str) -> QTableWidget:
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

    def _populate(self) -> None:
        for reg in self._model.all_registers():
            if reg.category not in ("遥测", "定值"):
                continue
            if not reg.can_read and not reg.can_write:
                continue
            table = self.tables[reg.category]
            row = table.rowCount()
            table.insertRow(row)

            name = f"0x{reg.address:04X}  {reg.name}"
            name_item = QTableWidgetItem(name)
            name_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )
            table.setItem(row, 0, name_item)

            coef_item = QTableWidgetItem(f"{reg.factor:g}")
            coef_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )
            coef_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            coef_item.setToolTip(
                "转发系数：原始寄存器值 = 配置值 ÷ 系数"
            )
            table.setItem(row, 1, coef_item)

            value_item = QTableWidgetItem("")
            table.setItem(row, 2, value_item)
            self._rows.append(
                (reg, reg.engineering, value_item, table, row)
            )

    def _load(self) -> None:
        for index, (reg, _original, item, table, row) in enumerate(
            self._rows
        ):
            value = reg.engineering
            item.setText(f"{value:g}")
            self._rows[index] = (reg, value, item, table, row)

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for reg, _original, _item, table, row in self._rows:
            haystack = f"{reg.name} 0x{reg.address:04X}".lower()
            table.setRowHidden(row, bool(query) and query not in haystack)

    def _accept(self) -> None:
        changed: list[ModbusRegister] = []
        for reg, original, item, _table, _row in self._rows:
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
