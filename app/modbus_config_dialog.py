"""Modbus 参数对话框：按遥测/定值分开显示寄存器（名称 + 系数 + 配置值）。"""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from app.modbus_model import ModbusModel, ModbusRegister
from app.param_dialog import ParamTableDialog


class ModbusConfigDialog(ParamTableDialog):
    def __init__(self, parent, model: ModbusModel) -> None:
        self._model = model
        self.changed: list[ModbusRegister] = []

        super().__init__(
            parent,
            "Modbus 参数",
            "配置值按工程值填写，原始寄存器值 = 配置值 ÷ 系数；"
            "Modbus 遥测与定值系数均在转发时处理（规格/转发表系数）。"
            "修改后作为手动覆盖。",
            [
                (
                    "遥测",
                    "遥测",
                    "Modbus 遥测系数在转发时处理"
                    "（原始寄存器值 = 配置值 ÷ 系数）",
                ),
                (
                    "定值",
                    "定值",
                    "Modbus 定值系数在转发时处理（规格/转发表系数）："
                    "原始寄存器值 = 配置值 ÷ 系数",
                ),
            ],
        )
        self.search_edit.setPlaceholderText("名称 / 地址")

        self._populate()

    def _populate(self) -> None:
        self.clear_rows()
        for reg in self._model.all_registers():
            if reg.category not in ("遥测", "定值"):
                continue
            if not reg.can_read and not reg.can_write:
                continue
            self.add_row(
                reg.category,
                f"0x{reg.address:04X}",
                f"0x{reg.address:04X}  {reg.name}",
                f"{reg.factor:g}",
                f"{reg.engineering:g}",
                coef_tooltip="转发系数：原始寄存器值 = 配置值 ÷ 系数",
                data=(reg, reg.engineering),
            )

    def on_accept(self) -> bool:
        changed: list[ModbusRegister] = []
        for entry in self._rows:
            reg, original = entry.data
            text = entry.value_item.text().strip()
            if not text:
                continue
            value = self.parse_number(
                text, reg.name or hex(reg.address)
            )
            if value is None:
                return False
            if abs(value - original) < 1e-9:
                continue
            if reg.address == 0x5001 and not 1 <= int(round(value)) <= 247:
                QMessageBox.warning(
                    self, "参数错误", "从站地址必须在 1–247 之间"
                )
                return False
            try:
                reg.set_engineering(value)
            except ValueError as exc:
                QMessageBox.warning(self, "参数错误", str(exc))
                return False
            if not 0 <= reg.value <= 0xFFFF:
                QMessageBox.warning(
                    self, "参数错误", f"{reg.name} 超出 16 位范围"
                )
                return False
            reg.manual = True
            changed.append(reg)

        self.changed = changed
        return True
