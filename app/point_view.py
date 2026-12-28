"""点值显示/读写辅助：数值解码展示、说明文本与数据区字节读写（无 Qt 依赖）。"""

from __future__ import annotations

from dataclasses import dataclass
from app.device_model import Group, Point, format_hex
from app.point_format import PointFormat


@dataclass(frozen=True)
class NumericDisplay:
    raw_hex: str
    raw_dec: str
    scale: float
    scale_text: str
    engineering: str
    show_decimal: bool


def read_point_bytes(group: Group, point: Point) -> bytes:
    if point.inf <= 0:
        return b""
    end = point.fun + point.inf
    if end > len(group.data):
        group.data.extend(b"\x00" * (end - len(group.data)))
    return bytes(group.data[point.fun:end])


def write_point_bytes(group: Group, point: Point, data: bytes) -> bool:
    if point.inf <= 0 or len(data) != point.inf:
        return False
    end = point.fun + point.inf
    if end > len(group.data):
        group.data.extend(b"\x00" * (end - len(group.data)))
    group.data[point.fun:end] = data
    return True


def numeric_display(
    point: Point, fmt: PointFormat, raw_bytes: bytes
) -> NumericDisplay:
    raw_value = fmt.decode_raw(raw_bytes)
    scale = fmt.effective_scale(point.factor)
    engineering_value = fmt.decode_eng(raw_bytes, point.factor)
    show_decimal = 0 < point.inf <= 4
    if fmt.is_float(point.inf) and point.inf == 4:
        raw_dec = f"{raw_value:g}"
    elif show_decimal:
        raw_dec = str(int(round(raw_value)))
    else:
        raw_dec = "-"
    engineering = f"{engineering_value:g}" if show_decimal else "-"
    return NumericDisplay(
        raw_hex=format_hex(raw_bytes),
        raw_dec=raw_dec,
        scale=scale,
        scale_text=f"{scale:g}",
        engineering=engineering,
        show_decimal=show_decimal,
    )


def numeric_note(
    point: Point, fmt: PointFormat, *, manual: bool = False
) -> str:
    note_parts: list[str] = []
    description = fmt.describe()
    if description:
        note_parts.append(description)
    if point.ied_dot:
        note_parts.append(f"ID={point.ied_dot}")
    if point.kind == "FIX" and point.value_type:
        note_parts.append(f"ValueType={point.value_type}")
    if point.kind == "YC" and manual:
        note_parts.append("手动覆盖")
    return " | ".join(note_parts)

