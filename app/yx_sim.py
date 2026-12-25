"""遥信模拟的手动指定状态控制（纯 Python 逻辑，不依赖 Qt）。

规则：
- 复选框勾选 = 合，取消勾选 = 分，实际值始终等于点表位 / 线圈值；
- 用户手动点过的点记入 manual，后续模型快照写入后由 apply_manual() 保持用户值；
- clear_manual() 只清手动指定，不动点映射；all_off() 把全部遥信置分并清手动指定。
"""

from __future__ import annotations

from typing import Any

from app.device_model import Group, Point


class YxSimController:
    def __init__(self) -> None:
        # 这三个 dict 原地增删，不整体重新赋值，外部共享引用可保持一致
        self.eb90_points: dict[str, tuple[Group, Point]] = {}
        self.mb_points: dict[str, Any] = {}
        self.manual: dict[str, bool] = {}

    @staticmethod
    def set_bit(group: Group, point: Point, value: bool) -> None:
        if point.kind != "YX" or not (0 <= point.inf < 8):
            return
        if point.fun >= len(group.data):
            group.data.extend(b"\x00" * (point.fun + 1 - len(group.data)))
        mask = 1 << point.inf
        if value:
            group.data[point.fun] = group.data[point.fun] | mask
        else:
            group.data[point.fun] = group.data[point.fun] & (~mask & 0xFF)

    @staticmethod
    def _read_bit(group: Group, point: Point) -> bool:
        byte_value = group.data[point.fun] if point.fun < len(group.data) else 0
        if not (0 <= point.inf < 8):
            return False
        return bool((byte_value >> point.inf) & 0x01)

    def apply_manual(self, group_key: tuple[int, int] | None = None) -> None:
        for key, value in self.manual.items():
            if key.startswith("mb:"):
                reg = self.mb_points.get(key)
                if reg is not None:
                    reg.value = int(value)
                    reg.manual = True
                continue
            entry = self.eb90_points.get(key)
            if entry is None:
                continue
            group, point = entry
            if group_key is not None and group.key != group_key:
                continue
            self.set_bit(group, point, value)

    def set_value(self, key: str, value: bool) -> bool:
        if key.startswith("mb:"):
            reg = self.mb_points.get(key)
            if reg is None:
                return False
            reg.value = int(value)
            return True
        entry = self.eb90_points.get(key)
        if entry is None:
            return False
        group, point = entry
        self.set_bit(group, point, value)
        return True

    def value_of(self, key: str) -> bool | None:
        if key.startswith("mb:"):
            reg = self.mb_points.get(key)
            return bool(reg.value) if reg is not None else None
        entry = self.eb90_points.get(key)
        if entry is None:
            return None
        group, point = entry
        return self._read_bit(group, point)

    def set_user(self, key: str, checked: bool) -> bool:
        """用户点击复选框：记录手动值并写入实际点。"""
        self.manual[key] = bool(checked)
        if key.startswith("mb:"):
            reg = self.mb_points.get(key)
            if reg is None:
                return False
            reg.manual = True
            reg.value = int(checked)
            return True
        return self.set_value(key, checked)

    def clear_manual(self) -> None:
        """清除手动指定（交回模型），保留当前点映射不丢失。"""
        self.manual.clear()
        for reg in self.mb_points.values():
            reg.manual = False

    def all_off(self) -> None:
        """所有已登记遥信置分，并清除全部手动指定。"""
        self.clear_manual()
        for group, point in self.eb90_points.values():
            self.set_bit(group, point, False)
        for reg in self.mb_points.values():
            reg.value = 0
