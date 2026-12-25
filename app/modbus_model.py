"""Modbus-RTU 寄存器模型。

上海版 XML 的映射：
    MeasureDefine.GroupNo        -> 保持寄存器地址
    SignalDefine.GroupNo+EntryNo -> 线圈地址（0x0001..0x0020）
    ControlDefine.IEDDot         -> 命令线圈地址（0x6001..）
    FixValDefine.IEDDot          -> 配置寄存器地址（0x5001..）
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

from app.device_model import parse_access


@dataclass
class ModbusRegister:
    area: str  # "holding" / "coil"
    address: int
    name: str
    kind: str = "YC"  # YC/YX/YK/FIX
    category: str = "遥测"
    factor: float = 1.0
    access: str = "R"  # R/W/RW
    value: int = 0
    manual: bool = False
    last_result: int | None = None
    last_time: str = ""

    @property
    def can_read(self) -> bool:
        return self.access in ("R", "RW")

    @property
    def can_write(self) -> bool:
        return self.access in ("W", "RW")

    @property
    def engineering(self) -> float:
        return self.value * self.factor

    def set_engineering(self, value: float) -> None:
        if self.factor == 0:
            raise ValueError("系数不能为 0")
        self.value = int(round(value / self.factor))


CONFIG_DEFAULTS: dict[int, int] = {
    0x5001: 0x15,  # 从机地址
    0x5002: 12,  # 电池容量 Ah
    0x5003: 2300,  # 活化截止电压 23.00V
    0x5004: 0,  # 电池容量衰减报警 %
    0x5005: 10000,  # 内阻告警 100.00mΩ
    0x5006: 180,  # 自动活化间隔 天
    0x5007: 30,  # 均充间隔 天
    0x5008: 20,  # 切换间隔 天
    0x5009: 0,  # 内阻测试间隔 天
}

# 上海规格/转发表系数（原始值 -> 工程值）。XML FixValDefine 的 Transcoe 固定为 1，
# 不承载这些寄存器的实际倍率，因此不使用 XML Transcoe 而按规格固定系数换算。
CONFIG_FACTORS: dict[int, float] = {
    0x5001: 1.0,   # 从站地址 1..247
    0x5002: 1.0,   # 电池容量 Ah
    0x5003: 0.01,  # 活化截止电压：2300 -> 23.00 V
    0x5004: 1.0,   # 电池容量衰减报警：原始值即 %
    0x5005: 0.01,  # 内阻告警值：10000 -> 100.00 mΩ
    0x5006: 1.0,   # 自动活化间隔：天
    0x5007: 1.0,   # 均充间隔：天
    0x5008: 1.0,   # 切换间隔：天
    0x5009: 1.0,   # 内阻测试间隔：天
}

# 电池模型真正驱动的状态线圈：地址 -> 模型快照字段。
# 其余状态位（含 0x0001 电池组1工作状态）默认保持 0/当前值，不由模型强制写成“合”。
MODEL_STATUS_COILS: dict[int, str] = {
    0x0003: "undervoltage",
    0x000D: "capacity_fault",
    0x0011: "ac_loss",
    0x0012: "activation",
}


class ModbusModel:
    def __init__(self) -> None:
        self.holding: dict[int, ModbusRegister] = {}
        self.coils: dict[int, ModbusRegister] = {}
        self.address = 0x15
        self.xml_path: Path | None = None
        self.last_command: tuple[int, bool] | None = None
        self.coil_word_mode = True  # 上海版 FC01 按 16 位字返回

    def clear(self) -> None:
        self.holding.clear()
        self.coils.clear()
        self.address = 0x15
        self.xml_path = None
        self.last_command = None
        self.coil_word_mode = True

    @staticmethod
    def _enabled(el: ET.Element) -> bool:
        return (el.get("Enable", "1") or "1").strip() != "0"

    @staticmethod
    def _int_attr(el: ET.Element, name: str, default: int = 0) -> int:
        try:
            return int((el.get(name) or "").strip() or default)
        except ValueError:
            return default

    @staticmethod
    def _float_attr(el: ET.Element, name: str, default: float = 1.0) -> float:
        try:
            return float((el.get(name) or "").strip() or default)
        except ValueError:
            return default

    @staticmethod
    def _decode(path: Path) -> str:
        return path.read_bytes().decode("gb18030", errors="replace").lstrip("\ufeff")

    @staticmethod
    def _category_for_holding(address: int) -> str:
        if 0x2000 <= address <= 0x2FFF:
            return "遥测"
        if 0x4000 <= address <= 0x4FFF:
            return "遥测"
        if 0x5000 <= address <= 0x5FFF:
            return "定值"
        return "其他"

    def load_xml(self, path: str | Path) -> None:
        path = Path(path)
        root = ET.fromstring(self._decode(path))

        self.holding.clear()
        self.coils.clear()
        self.address = 0x15
        self.last_command = None
        self.coil_word_mode = True

        config_factors: dict[int, float] = {}

        measure = root.find("MeasureDefine")
        if measure is not None:
            for el in list(measure):
                if not self._enabled(el):
                    continue
                address = self._int_attr(el, "GroupNo")
                if address <= 0:
                    continue
                name = (el.get("Name") or "").strip()
                factor = self._float_attr(el, "Factor", 1.0)
                category = self._category_for_holding(address)
                if category == "其他":
                    continue
                if category == "定值":
                    config_factors[address] = factor
                    # FixValDefine 通常也会定义；先建一个只读占位
                    if address not in self.holding:
                        self.holding[address] = ModbusRegister(
                            "holding",
                            address,
                            name,
                            kind="FIX",
                            category=category,
                            factor=CONFIG_FACTORS.get(address, factor),
                            access="R",
                        )
                    continue
                self.holding[address] = ModbusRegister(
                    "holding",
                    address,
                    name,
                    kind="YC",
                    category=category,
                    factor=factor,
                    access="R",
                )

        signals = root.find("SignalDefine")
        if signals is not None:
            for el in list(signals):
                if not self._enabled(el):
                    continue
                address = self._int_attr(el, "GroupNo") + self._int_attr(
                    el, "EntryNo"
                )
                if address <= 0:
                    continue
                name = (el.get("Name") or "").strip()
                self.coils[address] = ModbusRegister(
                    "coil",
                    address,
                    name,
                    kind="YX",
                    category="遥信",
                    access="R",
                )

        controls = root.find("ControlDefine")
        if controls is not None:
            for el in list(controls):
                if not self._enabled(el):
                    continue
                address = self._int_attr(el, "IEDDot")
                if address <= 0:
                    continue
                name = (el.get("Name") or "").strip()
                self.coils[address] = ModbusRegister(
                    "coil",
                    address,
                    name,
                    kind="YK",
                    category="遥控",
                    access="W",
                )

        # 状态区固定 32 位，XML 只定义实际使用的位，其余补预留
        for address in range(0x0001, 0x0021):
            if address not in self.coils:
                self.coils[address] = ModbusRegister(
                    "coil",
                    address,
                    "预留",
                    kind="YX",
                    category="遥信",
                    access="R",
                )

        for section_name in ("FixValDefine", "SetPointDefine"):
            section = root.find(section_name)
            if section is None:
                continue
            for el in list(section):
                if not self._enabled(el):
                    continue
                address = self._int_attr(el, "IEDDot")
                if address <= 0:
                    continue
                name = (el.get("Name") or "").strip()
                # 配置寄存器系数取规格/转发表系数，不使用 XML Transcoe（恒为 1）
                factor = CONFIG_FACTORS.get(
                    address, config_factors.get(address, 1.0)
                )
                access = parse_access(el.get("DataReference") or "")
                if access == "W":
                    self.holding.pop(address, None)
                    continue
                existing = self.holding.get(address)
                if existing is not None:
                    existing.name = name or existing.name
                    existing.factor = factor
                    existing.access = access if access != "RW" else "RW"
                    existing.kind = "FIX"
                    existing.category = "定值"
                else:
                    self.holding[address] = ModbusRegister(
                        "holding",
                        address,
                        name,
                        kind="FIX",
                        category="定值",
                        factor=factor,
                        access=access,
                    )

        self.xml_path = path
        self.reset_defaults()

    def reset_defaults(self) -> None:
        for address, value in CONFIG_DEFAULTS.items():
            reg = self.holding.get(address)
            if reg is not None:
                reg.value = value
                reg.manual = False
        for reg in self.holding.values():
            if reg.category != "定值":
                reg.value = 0
                reg.manual = False
        for reg in self.coils.values():
            reg.value = 0
            reg.manual = False
            reg.last_result = None
            reg.last_time = ""
        self.address = 0x15

    def counts(self) -> dict[str, int]:
        counts = {"遥测": 0, "遥信": 0, "遥控": 0, "定值": 0}
        for reg in list(self.holding.values()) + list(self.coils.values()):
            counts[reg.category] = counts.get(reg.category, 0) + 1
        return counts

    def all_registers(self, category: str = "") -> list[ModbusRegister]:
        registers = list(self.holding.values()) + list(self.coils.values())
        if category:
            registers = [r for r in registers if r.category == category]
        order = {"遥测": 0, "遥信": 1, "遥控": 2, "定值": 3}
        return sorted(
            registers,
            key=lambda r: (order.get(r.category, 99), r.area, r.address),
        )

    def find_holding(self, address: int) -> ModbusRegister | None:
        return self.holding.get(address)

    def find_coil(self, address: int) -> ModbusRegister | None:
        return self.coils.get(address)

    def read_holding(self, start: int, count: int) -> list[int]:
        values: list[int] = []
        for address in range(start, start + count):
            reg = self.holding.get(address)
            if reg is None or not reg.can_read:
                raise ValueError(f"非法寄存器地址 0x{address:04X}")
            values.append(reg.value & 0xFFFF)
        return values

    def read_coils(self, start: int, count: int) -> list[bool]:
        values: list[bool] = []
        for address in range(start, start + count):
            reg = self.coils.get(address)
            if reg is None or not reg.can_read:
                raise ValueError(f"非法线圈地址 0x{address:04X}")
            values.append(bool(reg.value))
        return values

    def write_holding(self, address: int, value: int) -> None:
        reg = self.holding.get(address)
        if reg is None or not reg.can_write:
            raise ValueError(f"寄存器不可写 0x{address:04X}")
        reg.value = value & 0xFFFF
        reg.manual = False

    def write_coil(self, address: int, value: bool) -> None:
        reg = self.coils.get(address)
        if reg is None or not reg.can_write:
            raise ValueError(f"线圈不可写 0x{address:04X}")
        reg.value = 1 if value else 0
        reg.manual = False
        if reg.category == "遥控":
            reg.last_result = 0x01
            reg.last_time = datetime.now().strftime("%H:%M:%S")
            self.last_command = (address, bool(value))

    def clear_manual(self) -> None:
        for reg in self.all_registers():
            reg.manual = False

    def set_manual(self, reg: ModbusRegister, value: int) -> None:
        reg.value = value & 0xFFFF
        reg.manual = True


def _set_holding(
    model: ModbusModel, address: int, raw: int, *, force: bool = False
) -> None:
    reg = model.holding.get(address)
    if reg is None or reg.manual:
        return
    if reg.category == "定值" and not force:
        return
    reg.value = max(0, min(0xFFFF, int(round(raw))))


def _set_coil(model: ModbusModel, address: int, value: bool) -> None:
    reg = model.coils.get(address)
    if reg is None or reg.manual:
        return
    reg.value = 1 if value else 0


def apply_modbus_snapshot(
    model: ModbusModel, snapshot: dict, area: str | None = None
) -> None:
    """把电池模型状态写入对应区域。

    area="holding"：只写保持寄存器（FC03 轮询时调用）。
    area="coil"：只写模型接管的 4 个状态线圈（FC01 轮询时调用）。
    area=None：两者都写（兼容直接调用）。
    注意：不再默认把 0x0001 置为合，也不覆盖非模型接管的状态线圈。
    """
    if area in (None, "holding"):
        _set_holding(model, 0x2001, snapshot.get("battery_voltage", 0) * 1000)
        _set_holding(model, 0x2002, 0)
        _set_holding(model, 0x2003, snapshot.get("capacitor_voltage", 0) * 1000)
        _set_holding(model, 0x2004, snapshot.get("charge_current", 0) * 1000)
        _set_holding(model, 0x2005, snapshot.get("discharge_current", 0) * 1000)
        _set_holding(
            model, 0x2006, snapshot.get("current_discharge_minutes", 0)
        )
        for address in (0x2007, 0x2008, 0x2009, 0x200A, 0x200B):
            _set_holding(model, address, 0)

        _set_holding(model, 0x4003, snapshot.get("max_discharge_minutes", 0))
        _set_holding(model, 0x4005, 0)
        _set_holding(model, 0x4009, snapshot.get("soc", 0) * 100)
        _set_holding(model, 0x400A, 0)

    if area in (None, "coil"):
        for address, role in MODEL_STATUS_COILS.items():
            _set_coil(model, address, bool(snapshot.get(role, False)))
