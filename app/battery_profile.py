"""电池模型与点表/协议默认值之间的领域逻辑（不依赖 Qt）。"""

from __future__ import annotations

import struct

from app.battery_model import role_for_point
from app.device_model import DeviceModel, Group, Point
from app.point_format import PointFormat
from app.point_format_store import point_key
from app.point_view import read_point_bytes
from app.protocol_defaults import default_for_point


def battery_default_values(
    device: DeviceModel,
    snapshot: dict,
    protocol_defaults: dict[str, float],
    formats: dict[str, PointFormat],
) -> dict[str, float]:
    defaults: dict[str, float] = {}
    for group in device.groups.values():
        for point in group.points:
            if point.kind not in ("YC", "FIX") or point.inf <= 0:
                continue
            key = point_key(point)
            if point.kind == "YC":
                role = role_for_point(point)
                if role is not None and role in snapshot:
                    defaults[key] = float(snapshot[role])
                    continue
                raw = group.data[point.fun : point.fun + point.inf]
                if len(raw) < point.inf:
                    raw += b"\x00" * (point.inf - len(raw))
                fmt = formats.get(key, PointFormat())
                try:
                    defaults[key] = fmt.decode_eng(raw, point.factor)
                except (ValueError, OverflowError, struct.error):
                    continue
                continue

            raw_default = default_for_point(point.name, protocol_defaults)
            if raw_default is None:
                continue
            fmt = formats.get(key, PointFormat())
            try:
                raw = fmt.encode_raw(raw_default, point.inf)
                defaults[key] = fmt.decode_eng(raw, point.factor)
            except (ValueError, OverflowError, struct.error):
                continue
    return defaults


def reset_model_protocol_settings(config) -> None:
    config.capacity_ah = 24.0
    config.float_voltage = 53.5
    config.charge_voltage = 57.0
    config.empty_voltage = 42.0
    config.undervoltage = 46.0
    config.cutoff = 43.2
    config.capacity_fault_soc = 5.0


def apply_model_setting(config, name: str, value: float) -> None:
    """用协议里的定值点驱动内部电池模型，不额外暴露模型参数。"""
    if "电池容量" in name and "剩余" not in name and "故障" not in name:
        config.capacity_ah = max(0.1, value)
    elif "活化放电截止电压" in name or "寿命监测放电截止电压" in name:
        config.cutoff = value / 100.0 if value > 100 else value
    elif "剩余报警容量" in name:
        config.capacity_fault_soc = max(0.0, min(100.0, value))
    elif "充电电压" in name:
        config.charge_voltage = value / 100.0 if value > 100 else value
    elif "浮充电压" in name:
        config.float_voltage = value / 100.0 if value > 100 else value
    elif "电池欠压告警" in name or "欠压告警值" in name:
        config.undervoltage = value / 100.0 if value > 100 else value


def sync_model_from_point_values(
    device: DeviceModel,
    config,
    protocol_defaults: dict[str, float],
    point_values: dict[str, float],
) -> None:
    for group in device.groups.values():
        for point in group.points:
            if point.kind != "FIX" or not point.can_read:
                continue
            value = point_values.get(point_key(point))
            if value is None:
                value = default_for_point(point.name, protocol_defaults)
            if value is not None:
                apply_model_setting(config, point.name, value)


def sync_model_from_group(
    group: Group,
    config,
    formats: dict[str, PointFormat],
) -> None:
    if group.kind != "FIX":
        return
    for point in group.points:
        if point.kind != "FIX" or point.inf <= 0:
            continue
        if not point.can_read:
            continue
        raw = read_point_bytes(group, point)
        fmt = formats.get(point_key(point), PointFormat())
        try:
            value = fmt.decode_eng(raw, point.factor)
        except (ValueError, OverflowError, struct.error):
            continue
        apply_model_setting(config, point.name, value)


def clear_model_values(
    device: DeviceModel, configured_keys: set[str]
) -> None:
    """清空模型角色点与点值配置涉及的数据位/字节。"""
    for group in device.groups.values():
        for point in group.points:
            role = role_for_point(point)
            if role is None and point_key(point) not in configured_keys:
                continue
            if role == "temperature" and any(
                word in point.name for word in ("告警", "阈值")
            ):
                continue
            if point.kind == "YX":
                if (
                    0 <= point.fun < len(group.data)
                    and 0 <= point.inf < 8
                ):
                    group.data[point.fun] &= ~(1 << point.inf) & 0xFF
            elif point.kind in ("YC", "FIX") and point.inf > 0:
                end = point.fun + point.inf
                if end > len(group.data):
                    group.data.extend(b"\x00" * (end - len(group.data)))
                group.data[point.fun:end] = b"\x00" * point.inf
