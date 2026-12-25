"""电池模型 + 点到角色的映射。

模型只维护 SOC/电压/电流/告警等状态，不直接依赖 Qt；
apply_snapshot() 负责把状态写到 XML 点表对应的数据区。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import struct

from app.device_model import DeviceModel, Point
from app.point_format import PointFormat
from app.point_format_store import point_key


@dataclass
class BatteryConfig:
    # 以下字段只作为内部模拟默认值，不出现在“电池参数”页，也不写入配置文件。
    capacity_ah: float = 24.0
    initial_soc: float = 100.0
    discharge_current: float = 10.0
    charge_current: float = 5.0
    activation_current: float = 10.0
    float_voltage: float = 53.5
    charge_voltage: float = 57.0
    empty_voltage: float = 42.0
    undervoltage: float = 46.0
    cutoff: float = 43.2
    capacity_fault_soc: float = 5.0
    temperature: float = 25.0
    # 按 point_key 保存的遥测/定值工程值；有值时优先于模型角色值
    point_values: dict[str, float] = field(default_factory=dict)


# 遥测/定值角色（只匹配 YC/FIX）
MEASURE_ROLES: list[tuple[str, tuple[str, ...]]] = [
    ("battery_voltage", ("电池电压", "后备电源电压")),
    ("capacitor_voltage", ("电容电压", "操作电压")),
    ("discharge_current", ("放电电流",)),
    ("charge_current", ("充电电流",)),
    ("soc", ("SOC", "电池电量", "电量")),
    ("max_discharge_minutes", ("最大放电时间",)),
    ("current_discharge_minutes", ("当前放电时长", "当前放电时间")),
    ("temperature", ("温度",)),
]

# 遥信角色：按去除空格后的完整名称精确匹配，避免子串误伤
# （例如“远程活化状态 / 自动活化状态”不能再一起被当成模型 activation）。
SIGNAL_ROLE_NAMES: dict[str, frozenset[str]] = {
    "phase_a_loss": frozenset({"A相失电", "A相失电告警", "A相失电告警信号"}),
    "phase_b_loss": frozenset({"B相失电", "B相失电告警", "B相失电告警信号"}),
    "phase_c_loss": frozenset({"C相失电", "C相失电告警", "C相失电告警信号"}),
    "ac_loss": frozenset({"交流失电", "交流失电告警", "交流失电告警信号"}),
    "activation": frozenset(
        {"活化状态", "活化状态信号", "寿命监测状态", "寿命监测状态信号"}
    ),
    "undervoltage": frozenset({"电池欠压告警", "电池欠压告警信号"}),
    "cutoff": frozenset({"电池欠压切除", "电池欠压切除信号"}),
    "insulation": frozenset({"直流绝缘", "直流绝缘告警", "直流绝缘告警信号"}),
    "capacity_fault": frozenset(
        {"电池容量故障", "电池容量故障告警", "电池容量故障告警信号"}
    ),
    "backup_running": frozenset({"后备电源运行状态"}),
}


def _norm_name(name: str) -> str:
    return (name or "").replace(" ", "").replace("　", "")


def _match(name: str, keywords: tuple[str, ...]) -> bool:
    lower = name.lower()
    return any(keyword.lower() in lower for keyword in keywords)


def role_for_point(point: Point) -> str | None:
    if point.kind == "YX":
        norm = _norm_name(point.name)
        for role, aliases in SIGNAL_ROLE_NAMES.items():
            if norm in aliases:
                return role
        return None
    if point.kind in ("YC", "FIX"):
        # 告警阈值/参数不是实测值，不能被模型快照当成电压/SOC等实测点覆盖
        if any(word in point.name for word in ("告警值", "阈值")):
            return None
        for role, keywords in MEASURE_ROLES:
            if _match(point.name, keywords):
                return role
        return None
    return None


@dataclass
class BatteryModel:
    config: BatteryConfig = field(default_factory=BatteryConfig)
    soc: float = 100.0
    ac_present: bool = True
    phase_loss: list[bool] = field(default_factory=lambda: [False, False, False])
    activation: bool = False
    insulation_fault: bool = False
    discharge_seconds: float = 0.0
    activation_seconds: float = 0.0
    max_discharge_minutes: float = 0.0
    discharge_current: float = 0.0
    charge_current: float = 0.0
    voltage: float = 53.5

    def __post_init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.soc = max(0.0, min(100.0, self.config.initial_soc))
        self.ac_present = True
        self.phase_loss = [False, False, False]
        self.activation = False
        self.insulation_fault = False
        self.discharge_seconds = 0.0
        self.activation_seconds = 0.0
        self.max_discharge_minutes = 0.0
        self.discharge_current = 0.0
        self.charge_current = 0.0
        self.voltage = (
            self.config.float_voltage
            if self.soc >= 99.99
            else self.config.charge_voltage
        )

    def start_activation(self) -> None:
        self.activation = True
        self.activation_seconds = 0.0
        self.discharge_seconds = 0.0
        self.max_discharge_minutes = 0.0

    def stop_activation(self) -> None:
        self.activation = False
        self.discharge_current = 0.0

    def ac_lost(self) -> bool:
        return (not self.ac_present) or sum(self.phase_loss) >= 2

    def tick(self, dt_s: float) -> None:
        if dt_s <= 0:
            return

        discharging = self.activation or self.ac_lost()
        if discharging:
            current = (
                self.config.activation_current
                if self.activation
                else self.config.discharge_current
            )
            self.discharge_current = max(0.0, current)
            self.charge_current = 0.0
            self.soc -= (
                self.discharge_current * dt_s / (self.config.capacity_ah * 3600.0) * 100.0
            )
            self.discharge_seconds += dt_s
            self.max_discharge_minutes = max(
                self.max_discharge_minutes, self.discharge_seconds / 60.0
            )
            if self.activation:
                self.activation_seconds += dt_s
        elif self.soc < 99.999:
            self.discharge_current = 0.0
            self.charge_current = max(0.0, self.config.charge_current)
            self.soc += (
                self.charge_current * dt_s / (self.config.capacity_ah * 3600.0) * 100.0
            )
        else:
            self.discharge_current = 0.0
            self.charge_current = 0.0

        self.soc = max(0.0, min(100.0, self.soc))

        if self.ac_lost() or self.activation:
            voltage = self.config.empty_voltage + (
                self.config.float_voltage - self.config.empty_voltage
            ) * (self.soc / 100.0)
            voltage -= self.discharge_current * 0.01
            self.voltage = max(self.config.empty_voltage, voltage)
        elif self.soc < 99.999:
            self.voltage = self.config.charge_voltage
        else:
            self.voltage = self.config.float_voltage

        if self.voltage <= self.config.cutoff:
            self.activation = False
            self.discharge_current = 0.0

    def snapshot(self) -> dict:
        ac_loss = self.ac_lost()
        undervoltage = self.voltage < self.config.undervoltage
        cutoff = self.voltage < self.config.cutoff
        capacity_fault = self.soc <= self.config.capacity_fault_soc
        return {
            "battery_voltage": self.voltage,
            "capacitor_voltage": self.config.float_voltage,
            "discharge_current": self.discharge_current,
            "charge_current": self.charge_current,
            "soc": self.soc,
            "max_discharge_minutes": self.max_discharge_minutes,
            "current_discharge_minutes": self.discharge_seconds / 60.0,
            "temperature": self.config.temperature,
            "phase_a_loss": self.phase_loss[0],
            "phase_b_loss": self.phase_loss[1],
            "phase_c_loss": self.phase_loss[2],
            "ac_loss": ac_loss,
            "activation": self.activation,
            "undervoltage": undervoltage,
            "cutoff": cutoff,
            "insulation": self.insulation_fault,
            "capacity_fault": capacity_fault,
            "backup_running": ac_loss or self.activation,
        }

    def state_text(self) -> str:
        if self.voltage <= self.config.cutoff:
            return "欠压切除"
        if self.activation:
            return "活化放电"
        if self.ac_lost():
            return "后备放电"
        if self.charge_current > 0:
            return "充电"
        return "浮充"


def apply_point_values(
    device: DeviceModel,
    point_values: dict[str, float],
    formats: dict[str, PointFormat] | None = None,
    group_key: tuple[int, int] | None = None,
) -> tuple[int, list[str]]:
    """把用户配置的遥测/定值工程值写入点表；group_key 限定只写某一组。"""
    if not point_values:
        return 0, []
    formats = formats or {}
    updated = 0
    notes: list[str] = []

    for group in device.groups.values():
        if group_key is not None and group.key != group_key:
            continue
        for point in group.points:
            key = point_key(point)
            if key not in point_values:
                continue
            if point.kind not in ("YC", "FIX") or point.inf <= 0:
                continue
            if point.kind == "FIX" and not point.can_read:
                continue

            fmt = formats.get(key, PointFormat())
            try:
                data = fmt.encode_eng(
                    float(point_values[key]), point.inf, point.factor
                )
            except (ValueError, OverflowError, struct.error) as exc:
                notes.append(f"{point.name}: {exc}")
                continue

            end = point.fun + point.inf
            if end > len(group.data):
                group.data.extend(b"\x00" * (end - len(group.data)))
            group.data[point.fun:end] = data
            updated += 1

    return updated, notes


def apply_snapshot(
    device: DeviceModel,
    snapshot: dict,
    formats: dict[str, PointFormat] | None = None,
    group_key: tuple[int, int] | None = None,
    point_values: dict[str, float] | None = None,
) -> tuple[int, list[str]]:
    """把模型状态写到匹配角色的点；group_key 限定只写某一组。"""
    formats = formats or {}
    updated = 0
    notes: list[str] = []

    for group in device.groups.values():
        if group_key is not None and group.key != group_key:
            continue
        for point in group.points:
            role = role_for_point(point)
            if role is None:
                continue
            if role == "temperature" and any(
                word in point.name for word in ("告警", "阈值")
            ):
                continue

            value = snapshot.get(role)
            if value is None:
                continue

            if point.kind == "YX":
                if not (0 <= point.inf < 8):
                    continue
                if point.fun >= len(group.data):
                    group.data.extend(
                        b"\x00" * (point.fun + 1 - len(group.data))
                    )
                mask = 1 << point.inf
                if bool(value):
                    group.data[point.fun] = (group.data[point.fun] | mask) & 0xFF
                else:
                    group.data[point.fun] = group.data[point.fun] & (~mask & 0xFF)
                updated += 1
                continue

            if point.kind not in ("YC", "FIX") or point.inf <= 0:
                continue
            if point.kind == "FIX" and not point.can_read:
                continue

            fmt = formats.get(point_key(point), PointFormat())
            try:
                data = fmt.encode_eng(float(value), point.inf, point.factor)
            except (ValueError, OverflowError, struct.error) as exc:
                notes.append(f"{point.name}: {exc}")
                continue

            end = point.fun + point.inf
            if end > len(group.data):
                group.data.extend(b"\x00" * (end - len(group.data)))
            group.data[point.fun:end] = data
            updated += 1

    if point_values:
        overridden, override_notes = apply_point_values(
            device, point_values, formats, group_key
        )
        updated += overridden
        notes.extend(override_notes)

    return updated, notes


def _extract_point_values(raw: object) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    point_values: dict[str, float] = {}
    for key, value in raw.items():
        try:
            point_values[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return point_values


def load_battery_config(
    path: str | Path, xml_stem: str | None = None
) -> BatteryConfig:
    """按 XML 型号读取点值配置，避免不同型号共用一套坐标值互相串表。

    新格式：{"version": 2, "profiles": {xml_stem: {"point_values": {...}}}}。
    xml_stem=None 时兼容读取旧版无型号单节格式（仅供测试/旧调用）。
    """
    path = Path(path)
    if not path.exists():
        return BatteryConfig()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return BatteryConfig()
    if not isinstance(obj, dict):
        return BatteryConfig()

    profiles = obj.get("profiles")
    if isinstance(profiles, dict):
        section = profiles.get(xml_stem or "")
        if isinstance(section, dict):
            return BatteryConfig(
                point_values=_extract_point_values(
                    section.get("point_values")
                )
            )
        return BatteryConfig()

    if xml_stem is None:
        return BatteryConfig(
            point_values=_extract_point_values(obj.get("point_values"))
        )
    # 有型号加载时不套用来源不明的旧版全局点值，防止跨型号污染
    return BatteryConfig()


def save_battery_config(
    path: str | Path,
    config: BatteryConfig,
    xml_stem: str | None = None,
) -> None:
    """保存点值配置；按 xml_stem 分节写入时保留其它型号已有的分节。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if xml_stem is None:
        payload = {"point_values": config.point_values}
    else:
        profiles: dict = {}
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(old, dict) and isinstance(
                    old.get("profiles"), dict
                ):
                    profiles = dict(old["profiles"])
            except (OSError, json.JSONDecodeError):
                profiles = {}
        if config.point_values:
            profiles[xml_stem] = {"point_values": config.point_values}
        else:
            profiles.pop(xml_stem, None)
        payload = {"version": 2, "profiles": profiles}

    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
