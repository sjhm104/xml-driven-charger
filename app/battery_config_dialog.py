"""电池参数：按当前装置类型表分别配置遥测/定值点（名称 + 系数 + 配置值）。"""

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

from app.battery_model import BatteryConfig
from app.device_model import DeviceModel, Point
from app.point_format import PointFormat
from app.point_format_store import point_key


class BatteryConfigDialog(QDialog):
    def __init__(
        self,
        parent,
        config: BatteryConfig,
        device: DeviceModel | None = None,
        defaults: dict[str, float] | None = None,
        formats: dict[str, PointFormat] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("电池参数")
        self.resize(720, 600)
        self._device = device
        self._defaults = defaults or {}
        self._formats = formats or {}
        # (key, point, 配置值控件, 所在表格, 行号)
        self._point_rows: list[
            tuple[str, Point, QTableWidgetItem, QTableWidget, int]
        ] = []
        self._extra_point_values: dict[str, float] = {}
        self.result_config: BatteryConfig | None = None

        layout = QVBoxLayout(self)
        tip = QLabel(
            "配置值按工程值填写，原始值 = 配置值 ÷ 系数；修改后才作为覆盖值保存。\n"
            "通用充电机协议：遥测系数在采集时处理（XML Factor），"
            "定值系数在转发时处理（XML Transcoe）。"
        )
        tip.setObjectName("secondaryLabel")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("搜索:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("参数名称")
        self.search_edit.setClearButtonEnabled(True)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        self.tab_widget = QTabWidget()
        self.tables: dict[str, QTableWidget] = {
            "YC": self._make_table(
                "遥测系数在采集时处理：原始值 = 配置值 ÷ 系数（XML Factor）"
            ),
            "FIX": self._make_table(
                "定值系数在转发时处理：原始值 = 配置值 ÷ 系数（XML Transcoe）"
            ),
        }
        self.tab_widget.addTab(self.tables["YC"], "遥测")
        self.tab_widget.addTab(self.tables["FIX"], "定值")
        self.tab_widget.setTabToolTip(0, "通用充电机协议：遥测系数在采集时处理")
        self.tab_widget.setTabToolTip(1, "通用充电机协议：定值系数在转发时处理")
        # 兼容旧引用，默认指向遥测表
        self.table = self.tables["YC"]
        layout.addWidget(self.tab_widget, 1)

        self.empty_label = QLabel("")
        self.empty_label.setObjectName("secondaryLabel")
        layout.addWidget(self.empty_label)

        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("配置值支持小数和负数。"))
        buttons.addStretch(1)
        self.clear_btn = QPushButton("恢复默认")
        self.cancel_btn = QPushButton("取消")
        self.ok_btn = QPushButton("确定")
        self.ok_btn.setProperty("accent", "primary")
        self.ok_btn.setDefault(True)
        buttons.addWidget(self.clear_btn)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.ok_btn)
        layout.addLayout(buttons)

        self.search_edit.textChanged.connect(self._apply_filter)
        self.clear_btn.clicked.connect(self._clear_point_values)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)

        self._populate_points()
        self._load(config)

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

    def _populate_points(self) -> None:
        self._point_rows = []
        for table in self.tables.values():
            table.setRowCount(0)
        if self._device is None or not self._device.groups:
            self.empty_label.setText("请先加载 XML，再配置电池参数。")
            return

        for group in self._device.sorted_groups():
            for point in group.points:
                if point.kind not in ("YC", "FIX") or point.inf <= 0:
                    continue
                key = point_key(point)
                table = self.tables["YC" if point.kind == "YC" else "FIX"]
                row = table.rowCount()
                table.insertRow(row)
                fmt = self._formats.get(key, PointFormat())
                scale = fmt.effective_scale(point.factor)

                name_item = QTableWidgetItem(point.name or "(未命名)")
                name_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                table.setItem(row, 0, name_item)

                coef_item = QTableWidgetItem(f"{scale:g}")
                coef_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                coef_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                coef_item.setToolTip(
                    "遥测：采集系数；定值：转发系数。原始值 = 配置值 ÷ 系数"
                )
                table.setItem(row, 1, coef_item)

                value_item = QTableWidgetItem("")
                value_item.setToolTip("留空=默认值")
                table.setItem(row, 2, value_item)
                self._point_rows.append(
                    (key, point, value_item, table, row)
                )

        if not self._point_rows:
            self.empty_label.setText(
                "当前 XML 没有可配置的遥测/定值点。"
            )

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for _key, point, _item, table, row in self._point_rows:
            table.setRowHidden(
                row, bool(query) and query not in point.name.lower()
            )

    def _load(self, config: BatteryConfig) -> None:
        known_keys = {row[0] for row in self._point_rows}
        self._extra_point_values = {
            key: value
            for key, value in config.point_values.items()
            if key not in known_keys
        }
        for key, _point, item, _table, _row in self._point_rows:
            value = config.point_values.get(key)
            if value is not None:
                item.setText(f"{value:g}")
            else:
                default = self._defaults.get(key)
                item.setText("" if default is None else f"{default:g}")

    def _clear_point_values(self) -> None:
        self._extra_point_values.clear()
        for key, _point, item, _table, _row in self._point_rows:
            default = self._defaults.get(key)
            item.setText("" if default is None else f"{default:g}")

    def _accept(self) -> None:
        point_values = dict(self._extra_point_values)
        for key, point, item, _table, _row in self._point_rows:
            text = item.text().strip()
            if not text:
                continue
            try:
                value = float(text)
            except ValueError:
                QMessageBox.warning(
                    self,
                    "参数错误",
                    f"{point.name or key} 的配置值不是有效数字：{text}",
                )
                return
            if not math.isfinite(value):
                QMessageBox.warning(
                    self,
                    "参数错误",
                    f"{point.name or key} 的配置值必须是有限数字",
                )
                return
            default = self._defaults.get(key)
            if default is not None and abs(value - default) < 1e-9:
                continue
            point_values[key] = value

        self.result_config = BatteryConfig(point_values=point_values)
        super().accept()
