"""底部报文监视 / 运行日志面板：视图、过滤、自动滚动与导出。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDateTime
from PySide6.QtGui import QBrush, QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import exporters
from app.ui_style import BLUE_TX, RED, field_label, mono_font


class LogPanel(QTabWidget):
    """报文监视 + 运行日志两个标签页，独立管理记录、过滤与导出。"""

    def __init__(self, parent=None, data_dir: str | Path | None = None) -> None:
        super().__init__(parent)
        self.data_dir = Path(data_dir) if data_dir is not None else Path.cwd()
        self.records: list[dict] = []
        self._build_frame_tab()
        self._build_event_tab()
        self.setMinimumHeight(190)
        self.setMaximumHeight(270)

    # ------------------------------------------------------------------ UI

    def _build_frame_tab(self) -> None:
        frame_widget = QWidget()
        frame_layout = QVBoxLayout(frame_widget)
        frame_layout.setContentsMargins(10, 10, 10, 10)
        frame_layout.setSpacing(6)
        frame_header = QHBoxLayout()
        frame_header.setSpacing(8)
        legend = QLabel(
            f'<span style="color:{RED}; font-weight:bold;">RX</span>'
            " / "
            f'<span style="color:{BLUE_TX}; font-weight:bold;">TX</span>'
        )
        frame_header.addWidget(legend)
        frame_header.addStretch(1)
        frame_header.addWidget(field_label("过滤:"))
        self.frame_filter_edit = QLineEdit()
        self.frame_filter_edit.setPlaceholderText("HEX")
        self.frame_filter_edit.setFixedWidth(170)
        self.frame_autoscroll_cb = QCheckBox("自动滚动")
        self.frame_autoscroll_cb.setChecked(True)
        self.export_frame_btn = QPushButton("导出...")
        self.clear_frame_btn = QPushButton("清空")
        frame_header.addWidget(self.frame_filter_edit)
        frame_header.addWidget(self.frame_autoscroll_cb)
        frame_header.addWidget(self.export_frame_btn)
        frame_header.addWidget(self.clear_frame_btn)
        self.frame_view = QPlainTextEdit()
        self.frame_view.setReadOnly(True)
        self.frame_view.setFont(mono_font(9))
        self.frame_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.frame_view.document().setMaximumBlockCount(5000)
        frame_layout.addLayout(frame_header)
        frame_layout.addWidget(self.frame_view, 1)
        self.addTab(frame_widget, "报文监视")

        self.clear_frame_btn.clicked.connect(self.clear_frame_log)
        self.frame_filter_edit.textChanged.connect(self.render_frame_log)
        self.export_frame_btn.clicked.connect(self.export_frames)

    def _build_event_tab(self) -> None:
        event_widget = QWidget()
        event_layout = QVBoxLayout(event_widget)
        event_layout.setContentsMargins(10, 10, 10, 10)
        event_layout.setSpacing(6)
        event_header = QHBoxLayout()
        event_header.setSpacing(8)
        event_header.addStretch(1)
        self.event_autoscroll_cb = QCheckBox("自动滚动")
        self.event_autoscroll_cb.setChecked(True)
        self.export_event_btn = QPushButton("导出...")
        self.clear_event_btn = QPushButton("清空")
        event_header.addWidget(self.event_autoscroll_cb)
        event_header.addWidget(self.export_event_btn)
        event_header.addWidget(self.clear_event_btn)
        self.event_view = QPlainTextEdit()
        self.event_view.setReadOnly(True)
        self.event_view.setFont(mono_font(9))
        self.event_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.event_view.document().setMaximumBlockCount(5000)
        event_layout.addLayout(event_header)
        event_layout.addWidget(self.event_view, 1)
        self.addTab(event_widget, "运行日志")

        self.clear_event_btn.clicked.connect(self.event_view.clear)
        self.export_event_btn.clicked.connect(self.export_events)

    # -------------------------------------------------------------- logging

    @staticmethod
    def _append_line(
        view: QPlainTextEdit, autoscroll: QCheckBox, line: str
    ) -> None:
        view.appendPlainText(line)
        if autoscroll.isChecked():
            bar = view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def log(self, tag: str, text: str) -> None:
        timestamp = QDateTime.currentDateTime().toString("HH:mm:ss.zzz")
        if tag == "WARN":
            line = f"[{timestamp}] 警告 {text}"
        elif tag == "ERR":
            line = f"[{timestamp}] 错误 {text}"
        else:
            line = f"[{timestamp}] {text}"
        self._append_line(self.event_view, self.event_autoscroll_cb, line)

    def log_frame(
        self, tag: str, text: str, frame=None
    ) -> None:
        timestamp = QDateTime.currentDateTime().toString("HH:mm:ss.zzz")
        line = f"[{timestamp}] {tag:<5} {text}"
        record = {
            "time": timestamp,
            "tag": tag,
            "text": text,
            "line": line,
            "frame": frame,
        }
        self.records.append(record)
        if len(self.records) > 5000:
            self.records.pop(0)
        if self.filter_matches(record):
            self._append_frame_line(record)

    def _append_frame_line(self, record: dict) -> None:
        color = RED if record["tag"] == "RX" else BLUE_TX
        cursor = self.frame_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        # 只有后续还要追加时才先换行，避免末尾留下空段落块
        if not self.frame_view.document().isEmpty():
            cursor.insertBlock()
        char_format = QTextCharFormat()
        char_format.setForeground(QBrush(QColor(color)))
        cursor.insertText(record["line"], char_format)
        self.frame_view.setTextCursor(cursor)
        if self.frame_autoscroll_cb.isChecked():
            bar = self.frame_view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def filter_matches(self, record: dict) -> bool:
        query = self.frame_filter_edit.text().strip().lower()
        if query and query not in record["text"].lower():
            return False
        return True

    def render_frame_log(self, *_args) -> None:
        self.frame_view.clear()
        for record in self.records:
            if self.filter_matches(record):
                self._append_frame_line(record)

    def clear_frame_log(self) -> None:
        self.records.clear()
        self.frame_view.clear()

    # -------------------------------------------------------------- exports

    def export_frames(self) -> None:
        records = [
            record for record in self.records if self.filter_matches(record)
        ]
        if not records:
            QMessageBox.information(
                self, "导出报文", "当前过滤条件下没有报文"
            )
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出报文",
            str(self.data_dir / "frames.txt"),
            "文本文件 (*.txt);;Markdown (*.md);;Word 文档 (*.docx)",
        )
        if not path:
            return
        target = self._ensure_suffix(Path(path), selected_filter)
        filter_text = self.frame_filter_edit.text().strip()
        try:
            suffix = target.suffix.lower()
            if suffix == ".docx":
                exporters.write_frames_docx(target, records, filter_text)
            elif suffix == ".md":
                exporters.write_frames_md(target, records, filter_text)
            else:
                exporters.write_frames_txt(target, records, filter_text)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self.log("INFO", f"已导出 {len(records)} 条报文: {target}")

    def export_events(self) -> None:
        text = self.event_view.toPlainText()
        if not text.strip():
            QMessageBox.information(self, "导出运行日志", "运行日志为空")
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出运行日志",
            str(self.data_dir / "events.txt"),
            "文本文件 (*.txt);;Markdown (*.md);;Word 文档 (*.docx)",
        )
        if not path:
            return
        target = self._ensure_suffix(Path(path), selected_filter)
        try:
            suffix = target.suffix.lower()
            if suffix == ".docx":
                exporters.write_events_docx(target, text)
            elif suffix == ".md":
                exporters.write_events_md(target, text)
            else:
                exporters.write_events_txt(target, text)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self.log("INFO", f"运行日志已导出: {target}")

    @staticmethod
    def _ensure_suffix(target: Path, selected_filter: str) -> Path:
        if target.suffix.lower() in (".txt", ".md", ".docx"):
            return target
        if "Word" in selected_filter:
            suffix = ".docx"
        elif "Markdown" in selected_filter:
            suffix = ".md"
        else:
            suffix = ".txt"
        return target.with_suffix(suffix)
