"""报文与运行日志导出（TXT / Markdown / Word），纯标准库实现，不依赖 Qt。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.docx_export import write_lines_docx

RX_COLOR = "D70015"
TX_COLOR = "0062CC"
WARN_COLOR = "B25000"
ERR_COLOR = "D70015"


def _exported_at() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def frame_text(record: dict) -> str:
    frame = record.get("frame")
    return frame.hex() if frame is not None else record["text"]


def frame_lines(records: list[dict]) -> list[str]:
    return [
        f"[{record['time']}] {record['tag']:<3} {frame_text(record)}"
        for record in records
    ]


def write_frames_txt(
    path: str | Path, records: list[dict], filter_text: str = ""
) -> None:
    exported = _exported_at()
    lines = [
        "充电机模拟器 报文记录",
        f"导出时间: {exported}",
        f"过滤条件: {filter_text or '全部'}",
        f"条数: {len(records)}",
        "",
    ]
    lines.extend(frame_lines(records))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def write_frames_md(
    path: str | Path, records: list[dict], filter_text: str = ""
) -> None:
    exported = _exported_at()
    lines = [
        "# 充电机模拟器 报文记录",
        "",
        f"- 导出时间：{exported}",
        f"- 过滤条件：{filter_text or '全部'}",
        f"- 条数：{len(records)}",
        "",
        "```text",
    ]
    lines.extend(frame_lines(records))
    lines.append("```")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_frames_docx(
    path: str | Path, records: list[dict], filter_text: str = ""
) -> None:
    exported = _exported_at()
    colored_lines = [
        (
            f"[{record['time']}] {record['tag']:<3} {frame_text(record)}",
            RX_COLOR if record["tag"] == "RX" else TX_COLOR,
        )
        for record in records
    ]
    write_lines_docx(
        path,
        "充电机模拟器 报文记录",
        [
            f"导出时间：{exported}",
            f"过滤条件：{filter_text or '全部'}",
            f"条数：{len(records)}",
        ],
        colored_lines,
    )


def write_events_txt(path: str | Path, text: str) -> None:
    Path(path).write_text(text, encoding="utf-8")


def write_events_md(path: str | Path, text: str) -> None:
    lines = [line for line in text.splitlines() if line.strip()]
    exported = _exported_at()
    out = [
        "# 充电机模拟器 运行日志",
        "",
        f"- 导出时间：{exported}",
        f"- 条数：{len(lines)}",
        "",
        "```text",
    ]
    out.extend(lines)
    out.append("```")
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")


def event_line_color(line: str) -> str | None:
    if line.startswith("[") and "]" in line:
        rest = line.split("]", 1)[1].lstrip()
        if rest.startswith("错误"):
            return ERR_COLOR
        if rest.startswith("警告"):
            return WARN_COLOR
    return None


def write_events_docx(path: str | Path, text: str) -> None:
    lines = [line for line in text.splitlines() if line.strip()]
    exported = _exported_at()
    colored_lines: list[str | tuple[str, str | None]] = []
    for line in lines:
        color = event_line_color(line)
        colored_lines.append((line, color) if color else line)
    write_lines_docx(
        path,
        "充电机模拟器 运行日志",
        [f"导出时间：{exported}", f"条数：{len(lines)}"],
        colored_lines,
    )
