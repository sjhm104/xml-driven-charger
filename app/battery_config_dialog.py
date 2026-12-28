"""电池参数：按当前装置类型表分别配置遥测/定值点（名称 + 系数 + 配置值）。"""

from __future__ import annotations

from app.battery_model import BatteryConfig
from app.device_model import DeviceModel, Point
from app.param_dialog import ParamTableDialog
from app.point_format import PointFormat
from app.point_format_store import point_key


class BatteryConfigDialog(ParamTableDialog):
    def __init__(
        self,
        parent,
        config: BatteryConfig,
        device: DeviceModel | None = None,
        defaults: dict[str, float] | None = None,
        formats: dict[str, PointFormat] | None = None,
    ) -> None:
        self._device = device
        self._defaults = defaults or {}
        self._formats = formats or {}
        self._extra_point_values: dict[str, float] = {}
        self.result_config: BatteryConfig | None = None

        super().__init__(
            parent,
            "电池参数",
            "配置值按工程值填写，原始值 = 配置值 ÷ 系数；修改后才作为覆盖值保存。\n"
            "通用充电机协议：遥测系数在采集时处理（XML Factor），"
            "定值系数在转发时处理（XML Transcoe）。",
            [
                (
                    "YC",
                    "遥测",
                    "通用充电机协议：遥测系数在采集时处理"
                    "（原始值 = 配置值 ÷ 系数，XML Factor）",
                ),
                (
                    "FIX",
                    "定值",
                    "通用充电机协议：定值系数在转发时处理"
                    "（原始值 = 配置值 ÷ 系数，XML Transcoe）",
                ),
            ],
            with_clear_button=True,
            buttons_hint="配置值支持小数和负数。",
        )

        self._populate_points()
        self._load(config)

    def _populate_points(self) -> None:
        self.clear_rows()
        if self._device is None or not self._device.groups:
            self.set_empty_text("请先加载 XML，再配置电池参数。")
            return

        for group in self._device.sorted_groups():
            for point in group.points:
                if point.kind not in ("YC", "FIX") or point.inf <= 0:
                    continue
                key = point_key(point)
                fmt = self._formats.get(key, PointFormat())
                scale = fmt.effective_scale(point.factor)
                self.add_row(
                    "YC" if point.kind == "YC" else "FIX",
                    key,
                    point.name or "(未命名)",
                    f"{scale:g}",
                    value_tooltip="留空=默认值",
                    coef_tooltip=(
                        "遥测：采集系数；定值：转发系数。"
                        "原始值 = 配置值 ÷ 系数"
                    ),
                    data=point,
                )

        if not self._rows:
            self.set_empty_text("当前 XML 没有可配置的遥测/定值点。")

    def _load(self, config: BatteryConfig) -> None:
        known_keys = {entry.key for entry in self._rows}
        self._extra_point_values = {
            key: value
            for key, value in config.point_values.items()
            if key not in known_keys
        }
        for entry in self._rows:
            value = config.point_values.get(entry.key)
            if value is not None:
                entry.value_item.setText(f"{value:g}")
            else:
                default = self._defaults.get(entry.key)
                entry.value_item.setText(
                    "" if default is None else f"{default:g}"
                )

    def on_clear(self) -> None:
        self._extra_point_values.clear()
        for entry in self._rows:
            default = self._defaults.get(entry.key)
            entry.value_item.setText(
                "" if default is None else f"{default:g}"
            )

    def on_accept(self) -> bool:
        point_values = dict(self._extra_point_values)
        for entry in self._rows:
            text = entry.value_item.text().strip()
            if not text:
                continue
            point: Point = entry.data
            value = self.parse_number(text, point.name or entry.key)
            if value is None:
                return False
            default = self._defaults.get(entry.key)
            if default is not None and abs(value - default) < 1e-9:
                continue
            point_values[entry.key] = value

        self.result_config = BatteryConfig(point_values=point_values)
        return True
