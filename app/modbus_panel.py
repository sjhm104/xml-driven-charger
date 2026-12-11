"""Modbus 寄存器面板。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.modbus_model import ModbusModel, ModbusRegister

CATEGORIES = ["全部", "状态", "运行", "历史", "配置", "命令"]


class ModbusPanel(QWidget):
    valueEdited = Signal(object)
    addressChanged = Signal(int)
    wordModeChanged = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.model: ModbusModel | None = None
        self._rows: list[ModbusRegister] = []
        self._updating = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        top.addWidget(QLabel("区域:"))
        self.category_combo = QComboBox()
        self.category_combo.addItems(CATEGORIES)
        top.addWidget(self.category_combo)
        top.addWidget(QLabel("状态字序:"))
        self.word_mode_combo = QComboBox()
        self.word_mode_combo.addItem("16 位字（上海版）", True)
        self.word_mode_combo.addItem("标准线圈位", False)
        top.addWidget(self.word_mode_combo)
        top.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("名称 / 地址")
        self.search_edit.setClearButtonEnabled(True)
        top.addWidget(self.search_edit, 1)
        self.restore_btn = QPushButton("恢复自动")
        top.addWidget(self.restore_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["地址", "名称", "原始值", "工程值", "读写", "说明"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((80, 230, 85, 95, 55)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table, 1)

        self.hint_label = QLabel(
            "运行/状态由电池模型驱动；手动修改后该点不再自动刷新。"
        )
        self.hint_label.setStyleSheet("color: #777;")
        layout.addWidget(self.hint_label)

        self.category_combo.currentIndexChanged.connect(self._rebuild)
        self.search_edit.textChanged.connect(self._rebuild)
        self.restore_btn.clicked.connect(self._restore_auto)
        self.word_mode_combo.currentIndexChanged.connect(self._on_word_mode)
        self.table.itemChanged.connect(self._on_item_changed)

    def set_model(self, model: ModbusModel | None) -> None:
        self.model = model
        if model is not None:
            index = self.word_mode_combo.findData(model.coil_word_mode)
            if index >= 0:
                self.word_mode_combo.blockSignals(True)
                self.word_mode_combo.setCurrentIndex(index)
                self.word_mode_combo.blockSignals(False)
        self._rebuild()

    def _on_word_mode(self) -> None:
        if self.model is None:
            return
        self.model.coil_word_mode = bool(self.word_mode_combo.currentData())
        self.wordModeChanged.emit(self.model.coil_word_mode)

    def _filtered(self) -> list[ModbusRegister]:
        if self.model is None:
            return []
        category = self.category_combo.currentText()
        query = self.search_edit.text().strip().lower()
        rows = []
        for reg in self.model.all_registers(
            "" if category == "全部" else category
        ):
            haystack = f"{reg.name} 0x{reg.address:04X}".lower()
            if query and query not in haystack:
                continue
            rows.append(reg)
        return rows

    def _rebuild(self, *_args) -> None:
        self._rows = self._filtered()
        self._updating = True
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self._rows))
            for row, reg in enumerate(self._rows):
                address_item = self._item(f"0x{reg.address:04X}")
                name_item = self._item(reg.name or "(未命名)")
                raw_item = self._item(self._raw_text(reg))
                eng_item = self._item(self._eng_text(reg))
                access_item = self._item(reg.access)
                note = reg.category
                if reg.factor != 1.0:
                    note += f" | 系数 {reg.factor:g}"
                if reg.manual:
                    note += " | 手动"
                note_item = self._item(note)

                editable = self._editable(reg)
                if editable:
                    raw_item.setFlags(
                        raw_item.flags() | Qt.ItemFlag.ItemIsEditable
                    )
                    eng_item.setFlags(
                        eng_item.flags() | Qt.ItemFlag.ItemIsEditable
                    )
                for column, item in enumerate(
                    (
                        address_item,
                        name_item,
                        raw_item,
                        eng_item,
                        access_item,
                        note_item,
                    )
                ):
                    self.table.setItem(row, column, item)
        finally:
            self.table.blockSignals(False)
            self._updating = False

    @staticmethod
    def _editable(reg: ModbusRegister) -> bool:
        if reg.area == "coil" and reg.category == "命令":
            return False
        return True

    @staticmethod
    def _item(text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        )
        return item

    @staticmethod
    def _raw_text(reg: ModbusRegister) -> str:
        if reg.area == "coil":
            return "1" if reg.value else "0"
        return str(reg.value)

    @staticmethod
    def _eng_text(reg: ModbusRegister) -> str:
        if reg.area == "coil":
            return "合" if reg.value else "分"
        return f"{reg.engineering:g}"

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or self.model is None:
            return
        row = item.row()
        column = item.column()
        if not (0 <= row < len(self._rows)) or column not in (2, 3):
            return
        reg = self._rows[row]
        if not self._editable(reg):
            self._rebuild()
            return

        text = item.text().strip()
        try:
            if reg.area == "coil":
                value = 1 if text in ("1", "合", "ON", "on") else 0
                if text not in ("0", "1", "分", "合", "ON", "OFF", "on", "off"):
                    raise ValueError
                reg.value = value
            elif column == 2:
                value = int(text, 0)
                if not 0 <= value <= 0xFFFF:
                    raise ValueError
                reg.value = value
            else:
                reg.set_engineering(float(text))
                if not 0 <= reg.value <= 0xFFFF:
                    raise ValueError
        except (ValueError, TypeError):
            self._rebuild()
            return

        reg.manual = True
        if reg.area == "holding" and reg.address == 0x5001:
            if 1 <= reg.value <= 247:
                self.model.address = reg.value
                self.addressChanged.emit(reg.value)
        self.valueEdited.emit(reg)
        self._refresh_row(row, reg)

    def _refresh_row(self, row: int, reg: ModbusRegister) -> None:
        self._updating = True
        self.table.blockSignals(True)
        try:
            self.table.item(row, 2).setText(self._raw_text(reg))
            self.table.item(row, 3).setText(self._eng_text(reg))
            note = reg.category
            if reg.factor != 1.0:
                note += f" | 系数 {reg.factor:g}"
            if reg.manual:
                note += " | 手动"
            self.table.item(row, 5).setText(note)
        finally:
            self.table.blockSignals(False)
            self._updating = False

    def refresh_values(self) -> None:
        if self.model is None or self._updating:
            return
        self._updating = True
        self.table.blockSignals(True)
        try:
            for row, reg in enumerate(self._rows):
                if row >= self.table.rowCount():
                    break
                self.table.item(row, 2).setText(self._raw_text(reg))
                self.table.item(row, 3).setText(self._eng_text(reg))
                note = reg.category
                if reg.factor != 1.0:
                    note += f" | 系数 {reg.factor:g}"
                if reg.manual:
                    note += " | 手动"
                self.table.item(row, 5).setText(note)
        finally:
            self.table.blockSignals(False)
            self._updating = False

    def _restore_auto(self) -> None:
        if self.model is None:
            return
        self.model.clear_manual()
        self._rebuild()
