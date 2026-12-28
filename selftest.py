"""核心自测：不需要串口和 DTU。

用法：
    .venv\\Scripts\\python.exe selftest.py
"""

from __future__ import annotations

from pathlib import Path
import atexit
import json
import shutil
import struct
import tempfile

from app.battery_model import (
    BatteryConfig,
    BatteryModel,
    apply_point_values,
    apply_snapshot,
    load_battery_config,
    role_for_point,
    save_battery_config,
)
from app.device_model import DeviceModel, Group, Point, format_hex, parse_hex
from app.fault_injector import FaultConfig, FaultInjector
from app.frame_codec import FrameCodec
from app.point_format import PointFormat
from app.point_format_store import load_formats, point_key, save_formats
from app.protocol_engine import ProtocolEngine
from app.protocol_defaults import apply_group_defaults, defaults_for_xml
from app.preset_store import apply_preset, collect_preset, load_preset, save_preset
from app.modbus_codec import ModbusCodec, crc16
from app.modbus_engine import ModbusEngine
from app.modbus_model import ModbusModel, ModbusRegister, apply_modbus_snapshot
from app.yx_sim import YxSimController
from app.xml_validator import validate_device

XML_PATH = Path(r"E:\充电机\充电机参考装置类型表\DMP2219_Pow_CQ1000WTJND.xml")
FIX_XML_PATH = Path(
    r"E:\充电机\增加定值读写\备份\mnt\Config\IEDDefine\WTJND.xml"
)
MODBUS_XML_PATH = Path(
    r"E:\充电机\充电机参考装置类型表\充电机\.xml文件\D30I-CQ1000WT24P48P220MD.xml"
)

# 用户用实物抓到的 5 组 0x1B01 报文（第 2/4/5 组与第 1/3 组重复）
REAL_READ_FRAMES = [
    "EB 90 0B 01 1B 01 00 18 12 5C 00 28 00 64 B5",
    "EB 90 0B 01 1B 01 00 18 12 5C 00 28 00 64 B5",
    "EB 90 0B 01 1B 01 00 18 12 C0 00 32 00 64 23",
    "EB 90 0B 01 1B 01 00 18 12 C0 00 32 00 64 23",
    "EB 90 0B 01 1B 01 00 18 12 5C 00 28 00 64 B5",
]

REQUEST_READ_0B01 = "EB 90 03 01 1B 01 9B"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  OK  {message}")


def _write_eb90_fixture(path: Path) -> Path:
    """无本机参考 XML 时生成同结构 EB90 测试表（10 组 / YC4 / YX19 / YK5 / FIX3）。"""
    lines = [
        '<?xml version="1.0" encoding="GB2312"?>',
        "<IEDDefine>",
    ]
    measures = [
        (1, 1, 0, 2, "电池电压", "0.001"),
        (1, 1, 2, 2, "电容电压", "0.001"),
        (1, 3, 0, 2, "最大放电时间", "1"),
        (1, 3, 2, 2, "当前放电时长", "1"),
    ]
    lines.append(f'<MeasureDefine Count="{len(measures)}">')
    for i, (g, e, fun, inf, name, factor) in enumerate(measures):
        lines.append(
            f'<MeasureDefine{i} GroupNo="{g}" EntryNo="{e}" FUN="{fun}" '
            f'INF="{inf}" IEDDot="{i}" Name="{name}" Factor="{factor}" Enable="1"/>'
        )
    lines.append("</MeasureDefine>")

    sig_byte0 = [
        "A 相失电告警信号",
        "B 相失电告警信号",
        "C 相失电告警信号",
        "活化状态信号",
        "电池欠压告警信号",
        "电池欠压切除信号",
        "直流绝缘告警信号",
        "电池容量故障告警信号",
    ]
    sigs: list[tuple[int, int, int, int, str]] = []
    for g, e, fun, names in (
        (1, 2, 0, sig_byte0),
        (1, 4, 0, sig_byte0),
        (1, 4, 1, ["交流失电告警", "操作电压欠压告警信号", "后备电源运行状态"]),
    ):
        for bit, name in enumerate(names):
            sigs.append((g, e, fun, bit, name))
    lines.append(f'<SignalDefine Count="{len(sigs)}">')
    for i, (g, e, fun, inf, name) in enumerate(sigs):
        lines.append(
            f'<SignalDefine{i} GroupNo="{g}" EntryNo="{e}" FUN="{fun}" '
            f'INF="{inf}" IEDDot="{i}" Name="{name}" Enable="1"/>'
        )
    lines.append("</SignalDefine>")

    ctrls = [
        (2, 1, "活化启动"),
        (2, 2, "活化停止"),
        (2, 3, "停止电池放电操作"),
        (2, 4, "绝缘电阻测试启动"),
        (26, 12, "恢复出厂设置"),
    ]
    lines.append(f'<ControlDefine Count="{len(ctrls)}">')
    for i, (g, e, name) in enumerate(ctrls):
        lines.append(
            f'<ControlDefine{i} GroupNo="{g}" EntryNo="{e}" FUN="4096" '
            f'INF="4096" IEDDot="{i}" Name="{name}" Enable="1"/>'
        )
    lines.append("</ControlDefine>")

    fixes = [
        ("电池容量", "4"),
        ("活化放电截止电压", "6"),
        ("电池剩余报警容量", "4"),
    ]
    lines.append('<FixValDefine Count="3">')
    for i, (name, vt) in enumerate(fixes):
        lines.append(
            f'<FixValDefine{i} GroupNo="27" EntryNo="1" FUN="{i * 2}" INF="2" '
            f'IEDDot="{i}" Transcoe="1.000000" ValueType="{vt}" '
            f'Name="{name}" Enable="1"/>'
        )
    lines.append("</FixValDefine>")
    lines.append("</IEDDefine>")
    path.write_text("\n".join(lines), encoding="gb18030")
    return path


def _write_modbus_fixture(path: Path) -> Path:
    """无上海版 XML 时生成同结构 Modbus 测试表（30 保持 + 32 状态 + 7 命令）。"""
    lines = [
        '<?xml version="1.0" encoding="GB2312"?>',
        "<IEDDefine>",
    ]
    measures: list[tuple[int, str, str]] = []
    names_2000 = [
        "电池组1电压", "电池组2电压", "操作电压", "电池充电电流", "电池放电电流",
        "当前电池活化时长", "电池组1距离下次活化", "电池组2距离下次活化",
        "距离下次内阻测试时间", "距离下次均充时间", "距离电池切换时间",
    ]
    for i, name in enumerate(names_2000):
        measures.append((0x2001 + i, name, "0.001" if i < 5 else "1"))
    names_4000 = [
        "电池组1活化次数", "电池组2活化次数", "电池组1最长活化时间",
        "电池组2最长活化时间", "电池组1上次活化时间", "电池组2上次活化时间",
        "电池组1当前内阻值", "电池组2当前内阻值", "电池组1剩余容量",
        "电池组2剩余容量",
    ]
    for i, name in enumerate(names_4000):
        measures.append((0x4001 + i, name, "0.01" if i >= 6 else "1"))

    lines.append(f'<MeasureDefine Count="{len(measures)}">')
    for i, (addr, name, factor) in enumerate(measures):
        lines.append(
            f'<MeasureDefine{i} GroupNo="{addr}" EntryNo="2" IEDDot="1" '
            f'Name="{name}" Factor="{factor}" Enable="1"/>'
        )
    lines.append("</MeasureDefine>")

    special_names = {
        3: "电池组1欠压告警",
        13: "电池组1容量告警",
        17: "交流失电告警信号",
        18: "活化状态信号",
    }
    lines.append('<SignalDefine Count="32">')
    for idx in range(32):
        addr = idx + 1
        group_no = 1 if idx < 16 else 17
        entry_no = idx if idx < 16 else idx - 16
        name = special_names.get(addr, f"状态{addr}")
        lines.append(
            f'<SignalDefine{idx} GroupNo="{group_no}" EntryNo="{entry_no}" '
            f'Name="{name}" Enable="1"/>'
        )
    lines.append("</SignalDefine>")

    cmd_names = [
        "活化启动", "活化停止", "放电停止", "清除活化数据",
        "一键清除数据", "启动内阻测试", "启动电池组切换",
    ]
    lines.append('<ControlDefine Count="7">')
    for i, name in enumerate(cmd_names):
        lines.append(
            f'<ControlDefine{i} IEDDot="{0x6001 + i}" Name="{name}" Enable="1"/>'
        )
    lines.append("</ControlDefine>")

    cfg_names = [
        "从机地址", "电池容量", "活化截止电压", "电池容量衰减报警",
        "内阻告警值", "自动活化间隔天数", "均充间隔天数", "切换间隔天数",
        "内阻测试间隔时间",
    ]
    lines.append('<FixValDefine Count="9">')
    for i, name in enumerate(cfg_names):
        lines.append(
            f'<FixValDefine{i} IEDDot="{0x5001 + i}" Transcoe="1.000000" '
            f'Name="{name}" Enable="1"/>'
        )
    lines.append("</FixValDefine>")
    lines.append("</IEDDefine>")
    path.write_text("\n".join(lines), encoding="gb18030")
    return path


def main() -> int:
    global XML_PATH, MODBUS_XML_PATH
    fixture_dir = Path(tempfile.mkdtemp(prefix="chargersim_selftest_"))
    atexit.register(shutil.rmtree, fixture_dir, True)
    using_real_eb = XML_PATH.exists()
    using_real_mb = MODBUS_XML_PATH.exists()
    if not using_real_eb:
        XML_PATH = _write_eb90_fixture(
            fixture_dir / "EB90_FALLBACK.xml"
        )
    if not using_real_mb:
        MODBUS_XML_PATH = _write_modbus_fixture(
            fixture_dir / "MB_FALLBACK.xml"
        )
    print(
        "  测试 XML 来源: EB90="
        + ("本机参考表" if using_real_eb else "内置合成表")
        + " | Modbus="
        + ("本机参考表" if using_real_mb else "内置合成表")
    )
    print("== 加载模型 ==")
    check(XML_PATH.exists(), f"XML 存在: {XML_PATH}")
    device = DeviceModel()
    device.load_xml(XML_PATH)
    protocol_defaults = defaults_for_xml(XML_PATH.stem)
    check(len(device.groups) == 10, f"组数 = {len(device.groups)}")
    counts = device.point_counts()
    check(
        counts["YC"] == 4 and counts["YX"] == 19 and counts["YK"] == 5,
        "遥测 4 / 遥信 19 / 遥控 5",
    )
    check(
        counts["FIX"] in (0, 3),
        f"定值点数 = {counts['FIX']}（合并表为 3）",
    )

    group = device.find(0x1B, 0x01)
    check(group is not None, "存在 0x1B/01 定值组")
    assert group is not None
    check(not group.read_seen, "定值组默认未读（等待 0x1B 请求）")
    apply_group_defaults(group, protocol_defaults)
    check(len(group.data) == 6, f"0x1B/01 数据区长度 = {len(group.data)}")
    check(
        format_hex(bytes(group.data)) == "00 18 12 5C 00 00",
        "协议默认值为 24AH / 47.00V / 不报警",
    )

    print("== 回放 5 组真实 0x1B01 响应 ==")
    # 真实帧比当前 3 行 XML 多一个只读“电池剩余容量”，回放时临时补上
    group.points.append(
        Point("FIX", "电池剩余容量", 0x1B, 0x01, 6, 2, access="R")
    )
    codec = FrameCodec()
    engine = ProtocolEngine(device)
    request_buf = bytearray(parse_hex(REQUEST_READ_0B01))
    requests = FrameCodec.extract(request_buf)
    check(len(requests) == 1 and requests[0].valid, "请求帧解析通过")
    request = requests[0]

    # 按真实帧的数据区设置组数据，再让引擎生成响应并逐字节比较
    for index, real_hex in enumerate(REAL_READ_FRAMES, 1):
        real = parse_hex(real_hex)
        group.data = bytearray(real[6:-1])
        response = engine.handle(request)
        assert response is not None
        check(
            format_hex(response) == real_hex,
            f"第 {index} 组真实帧逐字节一致",
        )

    print("== 写入回显 0x1A01 ==")
    write_request = parse_hex("EB 90 09 01 1A 01 00 18 12 5C 00 28 4E")
    write_frames = FrameCodec.extract(bytearray(write_request))
    check(len(write_frames) == 1 and write_frames[0].valid, "写请求帧解析通过")
    response = engine.handle(write_frames[0])
    assert response is not None
    check(
        format_hex(response) == format_hex(write_request),
        "0x1A01 6 字节写入只回显 6 字节",
    )

    print("== 控制/查询 ==")
    control_request = FrameCodec.extract(bytearray(parse_hex("EB 90 03 01 02 01 82")))[0]
    response = engine.handle(control_request)
    assert response is not None
    check(
        format_hex(response) == "EB 90 04 01 82 01 01 04",
        "0x02/01 控制成功应答",
    )

    query_request = FrameCodec.extract(bytearray(parse_hex("EB 90 03 01 01 01 81")))[0]
    response = engine.handle(query_request)
    assert response is not None
    check(
        format_hex(response) == "EB 90 07 01 81 01 00 00 00 00 05",
        "0x01/01 查询应答（数据区 4 字节）",
    )

    print("== 异常帧 ==")
    bad = bytearray(parse_hex("EB 90 03 01 1B 01 00"))
    frames = FrameCodec.extract(bad)
    check(len(frames) == 1 and not frames[0].valid, "错误校验和能被识别")

    partial = bytearray(parse_hex("EB 90 03 01 1B"))
    check(len(FrameCodec.extract(partial)) == 0, "半帧不会被误解析")
    partial.extend(parse_hex("01 9B"))
    check(len(FrameCodec.extract(partial)) == 1, "补齐后能解析")

    print("== 所有组请求分发 ==")
    for group in device.sorted_groups():
        if group.kind == "YK" and group.group_no == 0x1A:
            request_hex = FrameCodec.build(1, 0x1A, group.entry_no, b"\xFF\xFF")
        else:
            request_hex = FrameCodec.build(1, group.group_no, group.entry_no)
        group_requests = FrameCodec.extract(bytearray(request_hex))
        assert len(group_requests) == 1 and group_requests[0].valid
        response = engine.handle(group_requests[0])
        check(
            response is not None,
            f"组 0x{group.fun_type:04X}（{group.kind}）有应答",
        )

    print("== 当前定值表 WTJND.xml ==")
    if FIX_XML_PATH.exists():
        fix_device = DeviceModel()
        fix_device.load_xml(FIX_XML_PATH)
        check(len(fix_device.groups) == 1, "定值表只有 0x1B01 一个组")
        fix_group = fix_device.find(0x1B, 0x01)
        check(fix_group is not None, "存在 0x1B/01")
        assert fix_group is not None
        check(len(fix_group.points) == 3, "XML 里 3 个定值点")
        check(
            [p.name for p in fix_group.points]
            == ["电池容量", "活化放电截止电压", "电池剩余报警容量"],
            "定值点名称正确",
        )
        fix_defaults = defaults_for_xml(FIX_XML_PATH.stem)
        apply_group_defaults(fix_group, fix_defaults)
        check(
            len(fix_group.data) == 6,
            "严格按 XML 保持 6 字节数据区",
        )
        fix_engine = ProtocolEngine(fix_device)
        response = fix_engine.handle(request)
        assert response is not None
        check(
            format_hex(response)
            == format_hex(
                FrameCodec.build(
                    1, 0x1B, 0x01, parse_hex("00 18 12 5C 00 00")
                )
            ),
            "WTJND.xml 严格按 XML 回 0x1B01",
        )
    else:
        print(f"  SKIP 未找到 {FIX_XML_PATH}")

    print("== 故障注入 ==")
    base = parse_hex(REAL_READ_FRAMES[0])
    injector = FaultInjector()
    result = injector.apply(base, FaultConfig(), 1)
    check(
        result.data == base and result.delay_ms == 0 and not result.notes,
        "正常响应不变",
    )
    result = injector.apply(base, FaultConfig(drop_all=True), 1)
    check(result.data is None, "不回帧")
    injector.reset()
    first = injector.apply(base, FaultConfig(drop_every_n=2), 1)
    second = injector.apply(base, FaultConfig(drop_every_n=2), 1)
    check(first.data is not None and second.data is None, "每 2 帧丢 1 帧")
    result = injector.apply(base, FaultConfig(bad_checksum=True), 1)
    check(
        result.data is not None and result.data[-1] == (base[-1] ^ 0xFF),
        "错校验",
    )
    result = injector.apply(base, FaultConfig(wrong_address=True), 1)
    check(
        result.data is not None
        and result.data[3] == 2
        and (sum(result.data[:-1]) & 0xFF) == result.data[-1],
        "错地址且校验有效",
    )
    result = injector.apply(base, FaultConfig(short_frame=True), 1)
    check(
        result.data is not None and len(result.data) == len(base) - 1,
        "短帧少 1 字节",
    )
    result = injector.apply(base, FaultConfig(delay_ms=200), 1)
    check(result.delay_ms == 200, "延迟参数")

    print("== 组键解析 ==")
    check(DeviceModel.parse_group_key("27/1") == (0x1B, 0x01), "27/1 按十进制解析")
    check(
        DeviceModel.parse_group_key("1B/01") == (0x1B, 0x01),
        "1B/01 按十六进制解析",
    )
    check(
        DeviceModel.parse_group_key("0x1B/0x01") == (0x1B, 0x01),
        "0x1B/0x01 按十六进制解析",
    )

    print("== 预设 ==")
    preset = collect_preset(device)
    check("0x0101" in preset["values"], "预设包含 0x0101")
    preset_group = device.find(0x01, 0x01)
    assert preset_group is not None
    original = bytes(preset_group.data)
    preset_group.data[0] ^= 0xFF
    applied, skipped, notes = apply_preset(device, preset)
    check(applied > 0 and skipped == 0 and not notes, f"预设应用 {applied} 组")
    check(bytes(preset_group.data) == original, "预设恢复 0x0101 数据区")
    with tempfile.TemporaryDirectory() as temp_dir:
        preset_path = Path(temp_dir) / "preset.json"
        save_preset(preset_path, device)
        loaded = load_preset(preset_path)
        check(
            loaded["values"].get("0x0101") == preset["values"].get("0x0101"),
            "预设保存/加载",
        )

    print("== 点格式 ==")
    fmt = PointFormat("u16be")
    check(fmt.decode_raw(parse_hex("12 5C")) == 4700, "u16be 解码")
    check(fmt.encode_raw(4700, 2) == parse_hex("12 5C"), "u16be 编码")

    fmt = PointFormat("i16be")
    check(fmt.decode_raw(parse_hex("FF D8")) == -40, "i16be 解码负数")
    check(fmt.encode_raw(-40, 2) == parse_hex("FF D8"), "i16be 编码负数")

    fmt = PointFormat("u16be", offset=-40.0, scale=1.0)
    check(fmt.decode_eng(parse_hex("00 00"), 1.0) == -40, "偏移解码")
    check(fmt.encode_eng(0.0, 2, 1.0) == parse_hex("00 28"), "偏移编码")

    fmt = PointFormat("f32be")
    float_data = struct.pack(">f", 47.5)
    check(abs(fmt.decode_eng(float_data, 1.0) - 47.5) < 1e-5, "float32 解码")
    check(fmt.encode_eng(47.5, 4, 1.0) == float_data, "float32 编码")

    fmt = PointFormat("auto")
    check(fmt.decode_raw(parse_hex("12 5C")) == 4700, "auto 2 字节")
    check(
        fmt.decode_raw(parse_hex("00 00 00 00 00 00 00 64")) == 100,
        "auto 8 字节按原始大端",
    )
    try:
        fmt.encode_eng(100.0, 1, 0.01)
    except ValueError:
        overflow_rejected = True
    else:
        overflow_rejected = False
    check(
        overflow_rejected,
        "系数与字段宽度冲突（1 字节写 10000）时明确报错而不回退写错误值",
    )
    roundtrip_fmt = PointFormat("u16be")
    raw_rt = roundtrip_fmt.encode_eng(23.5, 2, 0.01)
    check(
        abs(roundtrip_fmt.decode_eng(raw_rt, 0.01) - 23.5) < 1e-6,
        "encode_eng 与 decode_eng 往返一致（23.5V / 0.01 系数）",
    )

    point = Point("YC", "温度", 1, 17, 0, 2)
    key = point_key(point)
    check(key == "1/17/0/2/YC", f"点键 = {key}")
    with tempfile.TemporaryDirectory() as temp_dir:
        format_path = Path(temp_dir) / "point_formats.json"
        save_formats(format_path, "DEMO", {key: PointFormat("i16be")})
        loaded = load_formats(format_path, "DEMO")
        check(loaded[key].code == "i16be", "点格式保存/加载")
        other = Point("YC", "浮点", 1, 3, 0, 4)
        save_formats(
            format_path,
            "OTHER",
            {point_key(other): PointFormat("f32be")},
        )
        check(
            load_formats(format_path, "DEMO")[key].code == "i16be"
            and load_formats(format_path, "OTHER")[
                point_key(other)
            ].code
            == "f32be",
            "不同 XML 的点格式互不覆盖",
        )

    print("== 电池模型 ==")
    model = BatteryModel()
    check(
        abs(model.soc - 100.0) < 1e-6 and abs(model.voltage - 53.5) < 1e-6,
        "初始 100% / 53.5V",
    )
    model.ac_present = False
    model.tick(3600)
    check(58.0 < model.soc < 59.0, f"放电 1 小时 SOC={model.soc:.2f}%")
    check(not model.snapshot()["undervoltage"], "1 小时未欠压")
    model.tick(3600)
    check(model.snapshot()["undervoltage"], "2 小时后欠压")
    model.reset()
    model.phase_loss = [True, False, False]
    snapshot = model.snapshot()
    check(snapshot["phase_a_loss"] and not snapshot["ac_loss"], "单相失电不报交流失电")
    model.phase_loss = [True, True, False]
    check(model.snapshot()["ac_loss"], "两相失电报交流失电")
    model.reset()
    model.start_activation()
    model.tick(600)
    snapshot = model.snapshot()
    check(
        snapshot["activation"] and 9.0 < model.max_discharge_minutes < 11.0,
        "活化放电 10 分钟",
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        config_path = Path(temp_dir) / "battery_config.json"
        yc_group = device.find(1, 1)
        assert yc_group is not None and yc_group.points
        point_value_key = point_key(yc_group.points[0])
        custom = BatteryConfig(point_values={point_value_key: 48.0})
        save_battery_config(config_path, custom)
        loaded = load_battery_config(config_path)
        check(
            loaded.point_values.get(point_value_key) == 48.0,
            "电池参数只保存点值配置",
        )
        check(
            loaded.capacity_ah == 24.0,
            "旧模型参数不写入配置文件",
        )
        config_path.write_text("not json", encoding="utf-8")
        check(
            load_battery_config(config_path).capacity_ah == 24.0,
            "坏参数文件回退默认",
        )

    yc_group = device.find(1, 1)
    assert yc_group is not None and yc_group.points
    point_value_key = point_key(yc_group.points[0])
    updated, notes = apply_point_values(
        device, {point_value_key: 48.0}, {}, yc_group.key
    )
    raw_value = int.from_bytes(
        yc_group.data[0:2], "big"
    )
    check(
        updated == 1 and not notes and raw_value == 48000,
        "配置点值按工程值写入遥测",
    )

    check(
        role_for_point(Point("YC", "电池电压", 1, 1, 0, 2))
        == "battery_voltage",
        "电池电压映射",
    )
    check(
        role_for_point(Point("YX", "A 相失电告警信号", 1, 2, 0, 0))
        == "phase_a_loss",
        "A 相失电映射",
    )
    check(
        role_for_point(Point("YX", "操作电压欠压告警信号", 1, 4, 1, 0))
        is None,
        "操作电压欠压告警不误判为遥测",
    )
    check(
        role_for_point(Point("YX", "远程活化状态", 1, 2, 0, 1)) is None
        and role_for_point(Point("YX", "自动活化状态", 1, 2, 1, 2)) is None
        and role_for_point(Point("YX", "寿命监测状态信号", 1, 2, 0, 3))
        == "activation",
        "遥信角色精确匹配：远程/自动活化不混作模型活化，寿命监测仍映射",
    )
    check(
        role_for_point(Point("YC", "操作电压告警值", 1, 3, 0, 2)) is None
        and role_for_point(Point("YC", "温度阈值", 1, 3, 2, 2)) is None,
        "阈值/告警设定值 YC 不映射为实测角色",
    )

    model.reset()
    model.ac_present = False
    model.tick(60)
    updated, notes = apply_snapshot(device, model.snapshot())
    check(updated > 0 and not notes, f"模型写入 {updated} 个点")
    data_0104 = bytes(device.find(1, 4).data)
    check((data_0104[1] & 0x05) == 0x05, "交流失电/后备投入位写入 0x0104")

    print("== XML 校验 ==")
    bad_xml = """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine>
<MeasureDefine Count="3">
<MeasureDefine0 GroupNo="1" EntryNo="1" FUN="0" INF="2" Name="A" Factor="1" Enable="1"/>
<MeasureDefine1 GroupNo="1" EntryNo="1" FUN="1" INF="2" Name="B重叠" Factor="1" Enable="1"/>
<MeasureDefine2 GroupNo="1" EntryNo="1" FUN="300" INF="2" Name="C越界" Factor="1" Enable="1"/>
</MeasureDefine>
<SignalDefine Count="3">
<SignalDefine0 GroupNo="1" EntryNo="2" FUN="0" INF="0" Name="X" Enable="1"/>
<SignalDefine1 GroupNo="1" EntryNo="2" FUN="0" INF="0" Name="X重复" Enable="1"/>
<SignalDefine2 GroupNo="1" EntryNo="2" FUN="0" INF="8" Name="Y坏位" Enable="1"/>
</SignalDefine>
</IEDDefine>
"""
    with tempfile.TemporaryDirectory() as temp_dir:
        bad_path = Path(temp_dir) / "bad.xml"
        bad_path.write_text(bad_xml, encoding="gb18030")
        bad_device = DeviceModel()
        bad_device.load_xml(bad_path)
        issues = validate_device(bad_device)
        messages = [str(issue) for issue in issues]
        check(len(messages) >= 4, f"发现问题 {len(messages)} 条")
        check(any("数据区重叠" in m for m in messages), "识别数据区重叠")
        check(any("同一字节/位" in m for m in messages), "识别遥信重复位")
        check(any("不在 0..7" in m for m in messages), "识别遥信位号越界")
        check(any("FUN=300" in m for m in messages), "识别 FUN 越界")

    print("== 多组定值读写 ==")
    multi_xml = """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine>
<FixValDefine Count="4">
<FixValDefine0 Id="0" GroupNo="27" EntryNo="1" FUN="0" INF="2" Name="电池容量" ValueType="4" Enable="1"/>
<FixValDefine1 Id="1" GroupNo="27" EntryNo="1" FUN="2" INF="2" Name="截止电压" ValueType="6" Enable="1"/>
<FixValDefine2 Id="2" GroupNo="27" EntryNo="2" FUN="0" INF="2" Name="周期" ValueType="4" Enable="1"/>
<FixValDefine3 Id="3" GroupNo="27" EntryNo="2" FUN="2" INF="2" Name="剩余" ValueType="4" Enable="1"/>
</FixValDefine>
</IEDDefine>
"""
    with tempfile.TemporaryDirectory() as temp_dir:
        multi_path = Path(temp_dir) / "multi.xml"
        multi_path.write_text(multi_xml, encoding="gb18030")
        multi_device = DeviceModel()
        multi_device.load_xml(multi_path)
        check(len(multi_device.groups) == 2, "合成 XML 有 2 个定值组")
        multi_device.find(0x1B, 0x01).data = bytearray(
            parse_hex("00 18 12 5C")
        )
        multi_device.find(0x1B, 0x02).data = bytearray(
            parse_hex("00 5A 08 66")
        )
        multi_engine = ProtocolEngine(multi_device)

        read_1 = FrameCodec.build(1, 0x1B, 0x01)
        read_2 = FrameCodec.build(1, 0x1B, 0x02)
        response_1 = multi_engine.handle(FrameCodec.extract(bytearray(read_1))[0])
        response_2 = multi_engine.handle(FrameCodec.extract(bytearray(read_2))[0])
        check(
            response_1
            == FrameCodec.build(1, 0x1B, 0x01, parse_hex("00 18 12 5C")),
            "0x1B01 读响应",
        )
        check(
            response_2
            == FrameCodec.build(1, 0x1B, 0x02, parse_hex("00 5A 08 66")),
            "0x1B02 读响应",
        )

        write_1 = FrameCodec.build(1, 0x1A, 0x01, parse_hex("00 1E 12 C0"))
        write_2 = FrameCodec.build(1, 0x1A, 0x02, parse_hex("00 3C 00 64"))
        response_1 = multi_engine.handle(FrameCodec.extract(bytearray(write_1))[0])
        response_2 = multi_engine.handle(FrameCodec.extract(bytearray(write_2))[0])
        check(response_1 == write_1, "0x1A01 写入回显")
        check(response_2 == write_2, "0x1A02 写入回显")
        check(
            format_hex(bytes(multi_device.find(0x1B, 0x01).data))
            == "00 1E 12 C0",
            "0x1A01 写入后组数据更新",
        )
        check(
            format_hex(bytes(multi_device.find(0x1B, 0x02).data))
            == "00 3C 00 64",
            "0x1A02 写入后组数据更新",
        )

    print("== DataReference 读写属性 ==")
    access_xml = """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine><FixValDefine Count="5">
<FixValDefine0 Id="0" GroupNo="27" EntryNo="1" FUN="0" INF="2" Name="电池容量" ValueType="4" Enable="1"/>
<FixValDefine1 Id="1" GroupNo="27" EntryNo="1" FUN="2" INF="2" Name="活化放电截止电压" ValueType="6" Enable="1"/>
<FixValDefine2 Id="2" GroupNo="27" EntryNo="1" FUN="4" INF="2" Name="电池剩余报警容量" ValueType="4" Enable="1"/>
<FixValDefine3 Id="3" GroupNo="27" EntryNo="1" FUN="6" INF="2" DataReference="R" Name="电池剩余容量" ValueType="4" Enable="1"/>
<FixValDefine4 Id="10" GroupNo="27" EntryNo="2" FUN="0" INF="2" DataReference="W" Name="只写参数" ValueType="4" Enable="1"/>
</FixValDefine></IEDDefine>"""
    with tempfile.TemporaryDirectory() as temp_dir:
        access_path = Path(temp_dir) / "ACCESS.xml"
        access_path.write_text(access_xml, encoding="gb18030")
        access_device = DeviceModel()
        access_device.load_xml(access_path)
        g1 = access_device.find(0x1B, 0x01)
        g2 = access_device.find(0x1B, 0x02)
        assert g1 is not None
        check(g2 is None, "只写定值点不进入点表")
        check(
            access_device.skipped_write_only == ["只写参数 (0x1B/02)"],
            "只写定值点被记录并忽略",
        )
        check(
            [p.access for p in g1.points] == ["RW", "RW", "RW", "R"],
            "DataReference R/RW 解析",
        )
        check(g1.read_length() == 8 and g1.write_length() == 6, "读写组长度")
        apply_group_defaults(g1, defaults_for_xml(access_path.stem))
        check(
            g1.data.hex() == "0018125c00000064",
            "只读剩余容量默认 100",
        )
        access_engine = ProtocolEngine(access_device)
        read_1 = FrameCodec.build(1, 0x1B, 0x01)
        response_1 = access_engine.handle(
            FrameCodec.extract(bytearray(read_1))[0]
        )
        check(
            response_1 is not None
            and len(response_1[6:-1]) == 8,
            "0x1B01 返回可读 8 字节",
        )

    print("== Modbus RTU 上海版 ==")
    check(MODBUS_XML_PATH.exists(), f"上海版 XML 存在: {MODBUS_XML_PATH}")
    check(
        crc16(bytes.fromhex("15 03 20 01 00 0B")) == 0x195D,
        "Modbus CRC16 示例",
    )
    mb_model = ModbusModel()
    mb_model.load_xml(MODBUS_XML_PATH)
    check(len(mb_model.holding) == 30, "保持寄存器 30 个")
    check(len(mb_model.coils) == 39, "线圈 39 个（32 状态 + 7 命令）")
    check(
        mb_model.counts()
        == {"遥测": 21, "遥信": 32, "遥控": 7, "定值": 9},
        "按遥测/遥信/遥控/定值分类",
    )
    check(
        mb_model.find_holding(0x5001).value == 0x15
        and mb_model.find_holding(0x5002).value == 12
        and mb_model.find_holding(0x5003).value == 2300,
        "配置默认值：地址 0x15 / 容量 12Ah / 截止 23.00V",
    )
    check(
        mb_model.find_holding(0x5003).factor == 0.01
        and mb_model.find_holding(0x5003).engineering == 23.0
        and mb_model.find_holding(0x5005).factor == 0.01
        and mb_model.find_holding(0x5005).engineering == 100.0,
        "配置寄存器按规格系数换算（0x5003=23.00V，0x5005=100.00mΩ），不取 XML Transcoe",
    )

    mb_engine = ModbusEngine(mb_model)
    mb_model.coils[0x0012].value = 1  # 活化状态
    status_req = bytes.fromhex("15 01 00 01 00 20 6F 06")
    status_frame = ModbusCodec.extract(bytearray(status_req))[0]
    check(status_frame.valid, "FC01 请求 CRC 正确")
    status_resp = mb_engine.handle(status_frame)
    check(
        status_resp
        == ModbusCodec.build(0x15, 0x01, bytes.fromhex("04 00 00 00 02")),
        "FC01 16 位字应答（0x0001 不默认置合）",
    )
    mb_model.coil_word_mode = False
    status_resp = mb_engine.handle(
        ModbusCodec.extract(bytearray(status_req))[0]
    )
    check(
        status_resp
        == ModbusCodec.build(0x15, 0x01, bytes.fromhex("04 00 00 02 00")),
        "FC01 标准线圈位应答",
    )
    mb_model.coil_word_mode = True

    runtime_req = ModbusCodec.build(0x15, 3, bytes.fromhex("20 01 00 0B"))
    runtime_resp = mb_engine.handle(
        ModbusCodec.extract(bytearray(runtime_req))[0]
    )
    check(
        runtime_resp is not None
        and runtime_resp[2] == 0x16
        and len(runtime_resp[3:-2]) == 22,
        "FC03 运行参数 11 个寄存器",
    )

    config_req = ModbusCodec.build(0x15, 3, bytes.fromhex("50 01 00 09"))
    config_resp = mb_engine.handle(
        ModbusCodec.extract(bytearray(config_req))[0]
    )
    assert config_resp is not None
    config_data = config_resp[3:-2]
    config_values = [
        int.from_bytes(config_data[i : i + 2], "big")
        for i in range(0, len(config_data), 2)
    ]
    check(
        config_values[:5] == [0x15, 12, 2300, 0, 10000],
        "FC03 配置参数读取",
    )

    bad_crc = bytearray(
        ModbusCodec.build(0x15, 3, bytes.fromhex("20 01 00 0B"))
    )
    bad_crc[-1] ^= 0xFF
    bad_frame = ModbusCodec.extract(bytearray(bad_crc))[0]
    check(not bad_frame.valid, "Modbus CRC 错误被识别")

    illegal = mb_engine.handle(
        ModbusCodec.extract(
            bytearray(ModbusCodec.build(0x15, 3, bytes.fromhex("00 01 00 01")))
        )[0]
    )
    check(
        illegal is not None
        and illegal[1] == 0x83
        and illegal[2] == 0x02,
        "非法寄存器返回异常码 0x02",
    )

    address_model = ModbusModel()
    address_model.load_xml(MODBUS_XML_PATH)
    address_engine = ModbusEngine(address_model)
    address_req = ModbusCodec.build(
        0x15, 6, bytes.fromhex("50 01 00 01")
    )
    address_resp = address_engine.handle(
        ModbusCodec.extract(bytearray(address_req))[0]
    )
    check(
        address_resp
        == ModbusCodec.build(0x01, 6, bytes.fromhex("50 01 00 01")),
        "0x06 写地址后按新地址应答",
    )
    check(address_model.address == 1, "从站地址变为 1")
    check(
        address_engine.handle(
            ModbusCodec.extract(bytearray(address_req))[0]
        )
        is None,
        "旧地址 0x15 不再响应",
    )

    command_req = ModbusCodec.build(1, 5, bytes.fromhex("60 01 FF 00"))
    command_resp = address_engine.handle(
        ModbusCodec.extract(bytearray(command_req))[0]
    )
    check(command_resp == command_req, "0x05 命令回显")
    check(
        address_engine.last_command == (0x6001, True),
        "0x6001 活化启动命令识别",
    )

    address_model.find_holding(0x2001).manual = True
    address_model.find_holding(0x2001).value = 12345
    apply_modbus_snapshot(address_model, BatteryModel().snapshot())
    check(
        address_model.find_holding(0x2001).value == 12345,
        "手动覆盖不被电池模型刷新",
    )

    print("== Modbus 快照分区与默认遥信 ==")
    clean_mb = ModbusModel()
    clean_mb.load_xml(MODBUS_XML_PATH)
    apply_modbus_snapshot(clean_mb, BatteryModel().snapshot(), area="coil")
    check(
        all(reg.value == 0 for reg in clean_mb.coils.values() if reg.kind == "YX"),
        "模型快照不会默认把任何状态线圈（含 0x0001）置为合",
    )
    clean_mb.coils[0x0007].value = 1  # 非模型接管的状态位
    clean_mb.find_holding(0x2001).value = 4321
    active_snapshot = BatteryModel().snapshot()
    active_snapshot["activation"] = True
    apply_modbus_snapshot(clean_mb, active_snapshot, area="coil")
    check(
        clean_mb.coils[0x0012].value == 1
        and clean_mb.coils[0x0007].value == 1
        and clean_mb.find_holding(0x2001).value == 4321,
        "area=coil 只写模型接管的状态线圈，不碰保持寄存器/其他状态位",
    )
    apply_modbus_snapshot(clean_mb, active_snapshot, area="holding")
    check(
        clean_mb.coils[0x0012].value == 1
        and clean_mb.find_holding(0x2001).value
        != 4321,
        "area=holding 只写保持寄存器，不碰状态线圈",
    )

    print("== 分帧重同步与残帧边界 ==")
    g1 = ModbusCodec.build(0x03, 0x03, bytes.fromhex("20 01 00 0B"))
    g2 = ModbusCodec.build(0x03, 0x03, bytes.fromhex("20 02 00 02"))
    noisy = bytearray(b"\xAA") + bytearray(g1) + bytearray(g2)
    frames = ModbusCodec.extract(noisy)
    check(
        [f.raw for f in frames if f.valid] == [g1, g2] and not noisy,
        "Modbus 前置 1 噪声字节（地址 0x03）后两条合法帧全部恢复且缓冲清空",
    )
    unk_short = bytearray(bytes.fromhex("15 77 00")) + bytearray(g1)
    frames = ModbusCodec.extract(unk_short)
    check(
        [f.raw for f in frames if f.valid] == [g1] and not unk_short,
        "Modbus 未知功能码不足 8 字节也不卡队首",
    )
    bad_crc_frame = bytearray(g1)
    bad_crc_frame[-1] ^= 0xFF
    bad_then_good = bad_crc_frame + bytearray(g2)
    frames = ModbusCodec.extract(bad_then_good)
    check(
        [f.raw for f in frames if f.valid] == [g2],
        "Modbus CRC 错帧后紧跟的合法帧不丢失",
    )
    w10 = ModbusCodec.build(
        0x15, 0x10, bytes.fromhex("50 02 00 02 04 00 18 00 28")
    )
    part = bytearray(w10[:5])
    check(
        ModbusCodec.extract(part) == [] and len(part) == 5,
        "Modbus 0x10 变长帧头部未齐时保留半帧等待",
    )
    part.extend(w10[5:])
    check(
        len(ModbusCodec.extract(part)) == 1 and not part,
        "Modbus 0x10 变长帧补齐后正常解析",
    )
    corrupt_len = bytearray(bytes.fromhex("15 10 20 00 00 FF 00 01 02 03"))
    corrupt_len.extend(g1)
    frames = ModbusCodec.extract(corrupt_len)
    check(
        any(f.valid and f.raw == g1 for f in frames),
        "Modbus 异常字节计数不导致长帧卡死",
    )

    print("== 电池点值按 XML 型号隔离 ==")
    with tempfile.TemporaryDirectory() as temp_dir:
        cfg_path = Path(temp_dir) / "battery_config.json"
        save_battery_config(
            cfg_path,
            BatteryConfig(point_values={"1/1/0/2/YC": 48.0}),
            "MODEL_A",
        )
        save_battery_config(
            cfg_path,
            BatteryConfig(point_values={"1/1/0/2/YC": 26.5}),
            "MODEL_B",
        )
        check(
            load_battery_config(cfg_path, "MODEL_A").point_values
            == {"1/1/0/2/YC": 48.0}
            and load_battery_config(cfg_path, "MODEL_B").point_values
            == {"1/1/0/2/YC": 26.5},
            "同一点键在不同型号配置文件中各自独立互不覆盖",
        )
        check(
            load_battery_config(cfg_path, "MODEL_C").point_values == {},
            "未保存过的型号不继承其他型号点值",
        )
        save_battery_config(cfg_path, BatteryConfig(), "MODEL_A")
        check(
            load_battery_config(cfg_path, "MODEL_A").point_values == {}
            and load_battery_config(cfg_path, "MODEL_B").point_values
            == {"1/1/0/2/YC": 26.5},
            "清空某型号点值不影响其他型号",
        )
        cfg_path.write_text(
            json.dumps({"point_values": {"legacy": 7.5}}), encoding="utf-8"
        )
        check(
            load_battery_config(cfg_path, None).point_values
            == {"legacy": 7.5}
            and load_battery_config(cfg_path, "MODEL_A").point_values == {},
            "旧版无型号配置可测试兼容读取，但不会套到具体型号上",
        )

    print("== 0x1A 按点权限写入与回显 ==")
    mix_fix_xml = """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine><FixValDefine Count="4">
<FixValDefine0 Id="0" GroupNo="27" EntryNo="3" FUN="0" INF="2" DataReference="R" Name="只读剩余容量" Enable="1"/>
<FixValDefine1 Id="1" GroupNo="27" EntryNo="3" FUN="2" INF="2" DataReference="RW" Name="电池容量" Enable="1"/>
<FixValDefine2 Id="2" GroupNo="27" EntryNo="3" FUN="4" INF="2" DataReference="W" Name="只写跳过参数" Enable="1"/>
<FixValDefine3 Id="3" GroupNo="27" EntryNo="3" FUN="6" INF="2" DataReference="RW" Name="设定周期" Enable="1"/>
</FixValDefine></IEDDefine>"""
    with tempfile.TemporaryDirectory() as temp_dir:
        mix_path = Path(temp_dir) / "MIXFIX.xml"
        mix_path.write_text(mix_fix_xml, encoding="gb18030")
        mix_dev = DeviceModel()
        mix_dev.load_xml(mix_path)
        mix_group = mix_dev.find(0x1B, 0x03)
        assert mix_group is not None
        check(
            len(mix_group.points) == 3 and len(mix_group.data) == 8,
            "交错组只保留 3 个可读/读写点，W 点跳过但偏移位置保留",
        )
        mix_group.data = bytearray(parse_hex("11 11 22 22 00 00 33 33"))
        mix_engine = ProtocolEngine(mix_dev)
        w_req = FrameCodec.build(1, 0x1A, 0x03, parse_hex("AA AA BB BB CC CC DD DD"))
        w_resp = mix_engine.handle(
            FrameCodec.extract(bytearray(w_req))[0]
        )
        assert w_resp is not None
        check(
            mix_group.data[0:2] == b"\x11\x11"
            and mix_group.data[2:4] == b"\xBB\xBB"
            and mix_group.data[4:6] == b"\x00\x00"
            and mix_group.data[6:8] == b"\xDD\xDD",
            "0x1A 不覆盖中间只读 R 点与 W 空洞，只写 RW 点偏移",
        )
        check(
            bytes(w_resp[6:-1])
            == parse_hex("11 11 BB BB 00 00 DD DD"),
            "0x1A 回显组内真实数据区（R 字节回真实值而非请求值）",
        )
        short_resp = mix_engine.handle(
            FrameCodec.extract(
                bytearray(FrameCodec.build(1, 0x1A, 0x03, parse_hex("FE DC BA 98")))
            )[0]
        )
        assert short_resp is not None
        check(
            short_resp[6:-1] == parse_hex("11 11 BA 98")
            and mix_group.data[6:8] == b"\xDD\xDD",
            "0x1A 短数据区只写覆盖到的点，回显长度与请求一致",
        )
        r_resp = mix_engine.handle(
            FrameCodec.extract(bytearray(FrameCodec.build(1, 0x1B, 0x03)))[0]
        )
        assert r_resp is not None
        check(
            bytes(r_resp[6:-1]) == bytes(mix_group.data[: mix_group.read_length()]),
            "0x1B 读回与组内可读数据区一致",
        )

    print("== 遥信手动覆盖控制器纯逻辑 ==")
    ctrl = YxSimController()
    g_yx = Group(1, 2, "YX", [Point("YX", "测试位", 1, 2, 0, 0)], bytearray(1))
    reg_yx = ModbusRegister("coil", 1, "测试线圈", kind="YX", category="遥信")
    ctrl.eb90_points["k"] = (g_yx, g_yx.points[0])
    ctrl.mb_points["mb:1"] = reg_yx
    check(
        ctrl.set_user("k", True)
        and ctrl.value_of("k") is True
        and ctrl.set_user("mb:1", False)
        and reg_yx.manual
        and reg_yx.value == 0,
        "控制器用户勾选/取消直接写合/分并记录手动标记",
    )
    ctrl.clear_manual()
    check(
        not ctrl.manual
        and "k" in ctrl.eb90_points
        and "mb:1" in ctrl.mb_points
        and not reg_yx.manual,
        "clear_manual 清手动指定但保留点映射",
    )
    ctrl.set_user("k", True)
    ctrl.set_user("mb:1", True)
    ctrl.all_off()
    check(
        ctrl.value_of("k") is False
        and ctrl.value_of("mb:1") is False
        and not ctrl.manual,
        "all_off 把所有已登记遥信置分并清空手动指定",
    )

    print("== 主窗口界面与遥信模拟（离屏） ==")
    gui_ok = run_gui_selftest(check)
    check(gui_ok, "主窗口界面与遥信切换测试通过")

    print("\nALL TESTS PASSED")
    return 0


def run_gui_selftest(check) -> bool:
    """不需要串口/显示器的主窗口回归测试。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    from app.battery_config_dialog import BatteryConfigDialog
    from app.main_window import MainWindow
    from app.modbus_config_dialog import ModbusConfigDialog

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    for t in (
        win.battery_timer,
        win._port_scan_timer,
        win._reconnect_timer,
        win._rx_timeout_timer,
    ):
        t.stop()
    temp_cfg_dir = tempfile.TemporaryDirectory()
    win.battery_config_path = Path(temp_cfg_dir.name) / "battery_config.json"
    win.formats_path = Path(temp_cfg_dir.name) / "point_formats.json"
    try:
        from PySide6.QtWidgets import QLabel

        removed_attrs = (
            "battery_ac_cb",
            "battery_phase_cbs",
            "battery_soc_label",
            "battery_voltage_label",
            "battery_state_label",
            "yx_forced_count_label",
        )
        check(
            all(not hasattr(win, name) for name in removed_attrs),
            "电池模型多余控件与旧强制计数标签已移除",
        )
        win.resize(1280, 780)
        win.show()
        app.processEvents()
        proto_labels = [
            lb
            for lb in win.findChildren(QLabel)
            if lb.text() == "协议:" and lb.isVisibleTo(win)
        ]
        assert proto_labels, "找不到协议标签"
        proto_gap = (
            win.protocol_combo.geometry().left()
            - proto_labels[0].geometry().right()
            - 1
        )
        serial_gap = None
        for lb in win.findChildren(QLabel):
            if lb.text() == "串口:" and lb.isVisibleTo(win):
                serial_gap = (
                    win.port_combo.geometry().left() - lb.geometry().right() - 1
                )
                break
        check(
            0 <= proto_gap <= 12 and serial_gap is not None and 0 <= serial_gap <= 12,
            f"标签与下拉框间距紧凑（协议 {proto_gap}px / 串口 {serial_gap}px）",
        )
        check(
            win.clear_yx_force_btn.isEnabled()
            and not win.clear_yx_force_btn.property("accent"),
            "遥信操作按钮常亮且为正常高对比按钮样式",
        )
        from PySide6.QtWidgets import QScrollArea

        scroll_areas = win.findChildren(QScrollArea)
        nav_card = win.category_list.parentWidget()
        left_widget = nav_card.parentWidget()
        nav_top = nav_card.mapTo(win, nav_card.rect().topLeft()).y()
        left_top = left_widget.mapTo(win, left_widget.rect().topLeft()).y()
        nav_bottom = nav_top + nav_card.height()
        batt_top = win.battery_group.mapTo(
            win, win.battery_group.rect().topLeft()
        ).y()
        check(
            len(scroll_areas) == 1
            and win.yx_sim_group.isAncestorOf(scroll_areas[0])
            and not any(
                "勾选为合" in lb.text()
                for lb in win.findChildren(QLabel)
            )
            and nav_top == left_top
            and 0 < batt_top - nav_bottom <= 16
            and 190 <= win.bottom_tabs.height() <= 270
            and 100 <= win.frame_view.height() <= 200,
            "左侧无外层滚动条且卡片贴顶排列、遥信说明已删、底部文本区高度适中",
        )
        win.hide()
        check(
            not win._open_port(silent=True),
            "未加载 XML 时拒绝打开串口",
        )

        # ---- EB90 ----
        win._load_xml_path(str(XML_PATH))
        check(win.device.groups and not win._yx_manual, "EB90 XML 加载成功")
        all_yx_zero = all(
            not (group.data[p.fun] & (1 << p.inf))
            for group in win.device.groups.values()
            for p in group.points
            if p.kind == "YX"
        )
        check(
            all_yx_zero
            and all(not cb.isChecked() for cb in win.yx_checkboxes.values())
            and all(lb.text() == "分" for lb in win.yx_state_labels.values()),
            "EB90 初始遥信全部为分，复选框均未勾选",
        )

        win.category = "YX"
        win._populate_category("YX")

        def row_of_point(group_no: int, entry_no: int, fun: int, inf: int) -> int:
            for row, spec in enumerate(win._row_specs):
                point = spec[2]
                if (
                    point.group_no == group_no
                    and point.entry_no == entry_no
                    and point.fun == fun
                    and point.inf == inf
                ):
                    return row
            raise AssertionError("找不到期望的遥信行")

        # 普通点：勾选=合，取消勾选=分，表格/徽标/位一致
        non_role_point = win.device.find(1, 4).points
        target = next(
            p
            for p in non_role_point
            if role_for_point(p) is None and 0 <= p.inf < 8
        )
        key = point_key(target)
        row = row_of_point(target.group_no, target.entry_no, target.fun, target.inf)
        win.yx_checkboxes[key].setChecked(True)
        item = win.table.item(row, 4)
        check(
            item.text() == "合"
            and item.font().bold()
            and win.yx_state_labels[key].text() == "合"
            and win.yx_checkboxes[key].isChecked(),
            "勾选遥信后实际位=合，表格红粗合，右侧徽标为合，复选框勾选",
        )
        win.yx_checkboxes[key].setChecked(False)
        item = win.table.item(row, 4)
        check(
            item.text() == "分"
            and win.yx_state_labels[key].text() == "分"
            and not win.yx_checkboxes[key].isChecked(),
            "取消勾选后实际位=分，表格与徽标均为分，复选框未勾选",
        )

        # 模型驱动点：模型写成合时复选框自动勾选；用户取消后按用户分保持；交回模型后再跟随模型
        win.battery_model.start_activation()
        win._apply_battery_snapshot((1, 2))
        win._refresh_current_values()
        act_point = next(
            p
            for p in win.device.find(1, 2).points
            if role_for_point(p) == "activation"
        )
        act_key = point_key(act_point)
        act_row = row_of_point(
            act_point.group_no, act_point.entry_no, act_point.fun, act_point.inf
        )
        check(
            win.yx_checkboxes[act_key].isChecked()
            and win.table.item(act_row, 4).text() == "合"
            and win.yx_state_labels[act_key].text() == "合",
            "模型把状态写成合时，复选框自动勾选、徽标只显示合",
        )
        win.yx_checkboxes[act_key].setChecked(False)
        win._apply_battery_snapshot((1, 2))
        win._refresh_current_values()
        check(
            not win.yx_checkboxes[act_key].isChecked()
            and win.yx_state_labels[act_key].text() == "分"
            and win.table.item(act_row, 4).text() == "分",
            "用户取消勾选后实际写分，轮询不被模型改回，复选框保持未勾选",
        )
        win._clear_yx_overrides()
        win._apply_battery_snapshot((1, 2))
        win._refresh_current_values()
        check(
            win.yx_checkboxes[act_key].isChecked()
            and win.yx_state_labels[act_key].text() == "合",
            "清除手动指定交回模型后，模型为合则复选框再次自动勾选",
        )
        win.battery_model.stop_activation()
        win._apply_battery_snapshot((1, 2))
        win._refresh_current_values()
        check(
            not win.yx_checkboxes[act_key].isChecked()
            and win.yx_state_labels[act_key].text() == "分"
            and win.table.item(act_row, 4).text() == "分",
            "模型退出活化写为分后，复选框自动取消勾选、徽标为分",
        )

        # 全部置分按钮
        keys_checked = [
            point_key(p)
            for p in win.device.find(1, 4).points
            if role_for_point(p) is None and 0 <= p.inf < 8
        ][:2]
        for k in keys_checked:
            win.yx_checkboxes[k].setChecked(True)
        win.clear_yx_force_btn.click()
        check(
            not win._yx_manual
            and all(not cb.isChecked() for cb in win.yx_checkboxes.values())
            and all(lb.text() == "分" for lb in win.yx_state_labels.values()),
            "点击全部置分后所有复选框取消、徽标为分",
        )

        # 制造残留：勾选多个 + 模型 activation=True + 历史写入位
        preset_key = next(
            k
            for k, (g, p) in win._yx_points.items()
            if g.key == (1, 4) and role_for_point(p) is None
        )
        win.yx_checkboxes[preset_key].setChecked(True)
        win.battery_model.start_activation()
        win.device.find(1, 4).data[1] |= 0xFF

        with tempfile.TemporaryDirectory() as temp_dir:
            next_xml = Path(temp_dir) / "SWITCH_TEST.xml"
            next_xml.write_text(
                """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine>
<SignalDefine Count="3">
<SignalDefine0 GroupNo="1" EntryNo="4" FUN="0" INF="0" Name="A相失电告警信号" Enable="1"/>
<SignalDefine1 GroupNo="1" EntryNo="4" FUN="0" INF="3" Name="活化状态信号" Enable="1"/>
<SignalDefine2 GroupNo="1" EntryNo="4" FUN="1" INF="0" Name="交流失电告警" Enable="1"/>
</SignalDefine>
</IEDDefine>
""",
                encoding="gb18030",
            )
            win._load_xml_path(str(next_xml))
            check(
                not win._yx_manual
                and all(
                    not cb.isChecked() for cb in win.yx_checkboxes.values()
                )
                and all(
                    not (g.data[p.fun] & (1 << p.inf))
                    for g in win.device.groups.values()
                    for p in g.points
                    if p.kind == "YX"
                ),
                "切换 XML 后旧勾选、手动指定与遥信位全部清空",
            )
            win._apply_battery_snapshot()
            win._sync_yx_sim_widgets()
            check(
                all(
                    not cb.isChecked() for cb in win.yx_checkboxes.values()
                )
                and all(lb.text() == "分" for lb in win.yx_state_labels.values()),
                "切换 XML 后电池模型已复位，轮询不会产生残留合位/勾选",
            )

        # ---- Modbus ----
        mb_index = win.protocol_combo.findData("modbus")
        win.protocol_combo.setCurrentIndex(mb_index)
        check(win.protocol_mode == "modbus", "切换到 Modbus RTU 模式")
        win._load_modbus_xml_path(str(MODBUS_XML_PATH))
        check(
            win.modbus_model.address == 0x15 and win.address_spin.value() == 0x15,
            "Modbus XML 加载后默认地址 0x15",
        )
        status_req = bytes.fromhex("15 01 00 01 00 20 6F 06")
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(status_req))[0]
        )
        check(
            win.modbus_model.coils[0x0001].value == 0
            and all(not cb.isChecked() for cb in win.yx_checkboxes.values())
            and all(lb.text() == "分" for lb in win.yx_state_labels.values()),
            "Modbus FC01 轮询后无默认合位，复选框均未勾选",
        )

        coil1_key = "mb:1"
        win.yx_checkboxes[coil1_key].setChecked(True)
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(status_req))[0]
        )
        check(
            win.modbus_model.coils[0x0001].value == 1
            and win.yx_checkboxes[coil1_key].isChecked()
            and win.yx_state_labels[coil1_key].text() == "合",
            "Modbus 勾选后置合且轮询保持合，复选框勾选、徽标为合",
        )
        win.yx_checkboxes[coil1_key].setChecked(False)
        check(
            win.modbus_model.coils[0x0001].value == 0
            and not win.yx_checkboxes[coil1_key].isChecked()
            and win.yx_state_labels[coil1_key].text() == "分",
            "Modbus 取消勾选后写分，复选框不勾选",
        )

        # Modbus 模型状态线圈：模型置合自动勾选，用户取消后保持分
        win.battery_model.start_activation()
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(status_req))[0]
        )
        check(
            win.modbus_model.coils[0x0012].value == 1
            and win.yx_checkboxes["mb:18"].isChecked()
            and win.yx_state_labels["mb:18"].text() == "合",
            "Modbus 模型活化位为合时复选框自动勾选",
        )
        win.yx_checkboxes["mb:18"].setChecked(False)
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(status_req))[0]
        )
        check(
            win.modbus_model.coils[0x0012].value == 0
            and not win.yx_checkboxes["mb:18"].isChecked(),
            "Modbus 用户取消活化勾选后线圈保持 0、复选框不勾选",
        )
        win.battery_model.stop_activation()
        win.clear_yx_force_btn.click()

        # 清除手动后映射仍可用
        win._clear_yx_overrides()
        win.yx_checkboxes["mb:1"].setChecked(True)
        check(
            win.modbus_model.coils[0x0001].value == 1,
            "清除手动后遥信映射仍可用（不丢 _modbus_yx_points）",
        )
        win.yx_checkboxes["mb:1"].setChecked(False)

        # FC03 只写保持寄存器，不改状态线圈；外部改线圈后复选框同步
        win.modbus_model.coils[0x0007].value = 1
        read_holding = ModbusCodec.build(
            0x15, 3, bytes.fromhex("20 01 00 0B")
        )
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(read_holding))[0]
        )
        check(
            win.modbus_model.coils[0x0007].value == 1
            and win.yx_checkboxes["mb:7"].isChecked(),
            "Modbus FC03 不改动状态线圈，且外部置合的线圈自动勾选复选框",
        )

        # 切换/重载 Modbus XML 后无残留
        win.modbus_model.coils[0x0012].value = 1
        win.yx_checkboxes["mb:18"].setChecked(True)
        win.battery_model.start_activation()
        win._load_modbus_xml_path(str(MODBUS_XML_PATH))
        check(
            not win._yx_manual
            and all(
                r.value == 0
                for r in win.modbus_model.coils.values()
                if r.kind == "YX"
            )
            and all(
                not cb.isChecked() for cb in win.yx_checkboxes.values()
            ),
            "重载 Modbus XML 后线圈/手动指定/复选框无残留",
        )

        # Modbus 规格系数修复后的模型截止电压与活化状态
        win._load_modbus_xml_path(str(MODBUS_XML_PATH))
        win.battery_model.start_activation()
        win.battery_model.tick(1.0)
        activation_ok = win.battery_model.activation
        win.battery_model.stop_activation()
        check(
            abs(win.battery_model.config.cutoff - 23.0) < 1e-6
            and activation_ok,
            "Modbus 加载后 cutoff=23.00V，模型活化启动后不被误欠压取消",
        )
        write_cutoff = ModbusCodec.build(
            0x15, 6, bytes.fromhex("50 03 09 2E")  # 2350 -> 23.50V
        )
        win._handle_modbus_frame(
            ModbusCodec.extract(bytearray(write_cutoff))[0]
        )
        check(
            abs(win.battery_model.config.cutoff - 23.5) < 1e-6
            and abs(win.modbus_model.holding[0x5003].engineering - 23.5)
            < 1e-6,
            "DTU 写 0x5003=2350 后模型与界面工程值均为 23.50V",
        )

        # 状态格式下拉框只在 Modbus 遥信分类显示
        def select_category(kind: str) -> None:
            for i in range(win.category_list.count()):
                item = win.category_list.item(i)
                if item.data(0x0100) == kind:
                    win.category_list.setCurrentRow(i)
                    break
            app.processEvents()

        select_category("YX")
        fmt_on_yx = (
            not win.modbus_word_combo.isHidden()
            and not win.modbus_format_label.isHidden()
        )
        select_category("YC")
        fmt_hidden_yc = (
            win.modbus_word_combo.isHidden()
            and win.modbus_format_label.isHidden()
        )
        select_category("FIX")
        fmt_hidden_fix = win.modbus_word_combo.isHidden()
        check(
            fmt_on_yx and fmt_hidden_yc and fmt_hidden_fix,
            "FC01 状态格式控件只在 Modbus 遥信分类显示，遥测/定值页隐藏",
        )

        # 窗口可见且当前表格有 Modbus 行时切回 EB90，不得因行规格混用崩溃
        select_category("YX")
        win.show()
        app.processEvents()
        win.protocol_combo.setCurrentIndex(win.protocol_combo.findData("eb90"))
        app.processEvents()
        check(
            win.protocol_mode == "eb90"
            and not win.device.groups
            and all(not cb.isChecked() for cb in win.yx_checkboxes.values())
            and win.modbus_word_combo.isHidden(),
            "窗口可见且有 Modbus 行时切回 EB90 不崩溃、无残留且隐藏状态格式框",
        )
        win.hide()

        # 死代码已移除 & 主题图标/矢量勾选检查
        check(
            not hasattr(win, "_unmapped_ranges")
            and not hasattr(win, "_current_group")
            and not hasattr(win, "_on_table_row_changed")
            and not hasattr(win, "_populate_extension_row")
            and win._yx_manual is win.yx_sim.manual,
            "主窗口死代码清理且遥信控制器共享引用一致",
        )
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QCheckBox
        from PySide6.QtCore import Qt

        cb_test = QCheckBox("像素测试")
        cb_test.setChecked(True)
        cb_test.resize(120, 28)
        cb_test.show()
        img = QImage(cb_test.width(), cb_test.height(), QImage.Format.Format_RGBA8888)
        img.fill(Qt.GlobalColor.white)
        cb_test.render(img)
        cb_test.close()
        blue = []
        for y in range(img.height()):
            for x in range(24):
                c = img.pixelColor(x, y)
                if abs(c.red()) < 30 and abs(c.green() - 122) < 30 and c.blue() > 220:
                    blue.append((x, y))
        check(
            len(blue) > 40
            and not app.windowIcon().isNull()
            and "QCheckBox::indicator" not in app.styleSheet(),
            "窗口图标已设置且勾选框由矢量样式绘制（QSS 无位图覆盖规则）",
        )

        # 协议下拉显示名称、报文监视过滤不再有 RX/TX 下拉、所有下拉弹窗在输入框下方
        from PySide6.QtWidgets import QComboBox
        check(
            [win.protocol_combo.itemText(i) for i in range(win.protocol_combo.count())]
            == ["通用充电机协议", "Modbus RTU"]
            and [win.protocol_combo.itemData(i) for i in range(win.protocol_combo.count())]
            == ["eb90", "modbus"],
            "协议下拉显示为通用充电机协议 / Modbus RTU（内部值不变）",
        )
        check(
            not hasattr(win, "frame_filter_combo")
            and win._frame_filter_matches({"tag": "RX", "text": "EB 90 03 01 01 01 81"})
            and win._frame_filter_matches({"tag": "TX", "text": "EB 90 05 01 81 01 00 00 85"})
            and hasattr(win, "frame_filter_edit"),
            "报文监视已移除全部/RX/TX 下拉过滤，仅保留 HEX 文本框过滤",
        )
        from PySide6.QtCore import QPoint

        win.show()
        app.processEvents()
        popups_ok = True
        combos = win.findChildren(QComboBox)
        if not combos or not all(
            type(c).__name__ == "MacComboBox" for c in combos
        ):
            popups_ok = False
        for combo in combos:
            if not combo.isVisibleTo(win) or combo.count() == 0:
                continue
            combo_top = combo.mapToGlobal(QPoint(0, 0))
            combo.showPopup()
            app.processEvents()
            view = combo.view()
            view_top = view.mapToGlobal(QPoint(0, 0))
            if not (
                view_top.y() >= combo_top.y() + combo.height()
                and abs(view_top.x() - combo_top.x()) <= 2
            ):
                popups_ok = False
            combo.hidePopup()
            app.processEvents()
        win.hide()
        app.processEvents()
        check(
            popups_ok,
            "所有下拉框均为 MacComboBox 且弹窗显示在输入框下方不覆盖输入框",
        )

        # EB90 伪长头残帧在超时后被清理，随后真实帧能正常解析
        real_req = FrameCodec.build(1, 0x01, 0x01)
        win.protocol_mode = "eb90"
        win._rx_buffer = bytearray(b"\xEB\x90\xC8\x01\x01") + bytearray(real_req)
        win._last_rx_ms = 10_000
        check(
            not win._check_rx_timeout(10_020)
            and len(win._rx_buffer) > 0
            and win._check_rx_timeout(10_000 + 100)
            and not win._rx_buffer,
            "EB90 伪长头残帧空闲超时后清空缓冲",
        )
        win._rx_buffer.extend(real_req)
        recovered = FrameCodec.extract(win._rx_buffer)
        check(
            len(recovered) == 1 and recovered[0].valid and not win._rx_buffer,
            "残帧清理后紧随的真实 EB90 帧正常解析",
        )

        # 主窗口跨 XML 点值隔离联动
        win._load_xml_path(str(XML_PATH))
        yc_point = win.device.find(1, 1).points[0]
        yc_key = point_key(yc_point)
        save_battery_config(
            win.battery_config_path,
            BatteryConfig(point_values={yc_key: 48.0}),
            XML_PATH.stem,
        )
        win._load_xml_path(str(XML_PATH))
        saved_for_a = win.battery_model.config.point_values.get(yc_key)
        with tempfile.TemporaryDirectory() as temp_dir:
            other_xml = Path(temp_dir) / "OTHER_MODEL_X.xml"
            other_xml.write_text(
                """<?xml version="1.0" encoding="GB2312"?>
<IEDDefine><MeasureDefine Count="1">
<MeasureDefine0 GroupNo="1" EntryNo="1" FUN="0" INF="2" Name="另一种型号电压" Factor="1" Enable="1"/>
</MeasureDefine></IEDDefine>""",
                encoding="gb18030",
            )
            win._load_xml_path(str(other_xml))
            other_vals = dict(win.battery_model.config.point_values)
            win._apply_battery_snapshot()
            raw_after = bytes(win.device.find(1, 1).data[:2])
            win._load_xml_path(str(XML_PATH))
            check(
                saved_for_a == 48.0
                and yc_key not in other_vals
                and int.from_bytes(raw_after, "big") != 48000
                and win.battery_model.config.point_values.get(yc_key) == 48.0,
                "主窗口切换 XML 不套用其他型号点值，切回原型号又恢复本型号配置",
            )

        # EB90 遥测表格手动值支持覆盖保持，不被模型轮询冲掉
        win._load_xml_path(str(XML_PATH))
        win.battery_model.config.point_values = {}
        win._reset_model_protocol_settings()
        win.battery_model.reset()
        win.category = "YC"
        win._populate_category("YC")
        yc_row = next(
            i
            for i, spec in enumerate(win._row_specs)
            if spec[2].group_no == 1
            and spec[2].entry_no == 1
            and spec[2].fun == 0
        )
        hex_item = win.table.item(yc_row, 4)
        hex_item.setText("17 70")
        manual_saved = win._yc_manual.get(yc_key) == parse_hex("17 70")
        note_shown = "手动覆盖" in (win.table.item(yc_row, 8).text() or "")
        win._apply_battery_snapshot((1, 1))
        win._refresh_current_values()
        after_poll_manual = (
            win._read_point_bytes(win.device.find(1, 1), yc_point)
            == parse_hex("17 70")
            and win.table.item(yc_row, 4).text() == "17 70"
        )
        win._reset_data()
        win.battery_model.reset()
        win._apply_battery_snapshot((1, 1))
        after_clear_manual = (
            win._yc_manual == {}
            and win._read_point_bytes(win.device.find(1, 1), yc_point)
            != parse_hex("17 70")
        )
        check(
            manual_saved and note_shown and after_poll_manual and after_clear_manual,
            "EB90 手动改遥测写入覆盖保持且说明标注手动覆盖，重置后交回模型刷新",
        )

        # 第 6 列系数统一存 PointFormat.scale、可重复编辑并持久化到点格式 sidecar
        win._load_xml_path(str(XML_PATH))
        g_fix = win.device.find(0x1B, 0x01)
        assert g_fix is not None
        win._apply_protocol_defaults_to_group(g_fix)
        g_fix.read_seen = True
        win.category = "FIX"
        win._populate_category("FIX")
        fix_row = next(
            i for i, spec in enumerate(win._row_specs)
            if spec[2].name == "电池容量"
        )
        p_fix = win._row_specs[fix_row][2]
        orig_factor = p_fix.factor
        key_fix = point_key(p_fix)
        item6 = win.table.item(fix_row, 6)
        editable_flag = bool(item6.flags() & Qt.ItemFlag.ItemIsEditable)
        item6.setText("0.5")
        first_scale = win._format_for(p_fix).scale
        item6.setText("0.25")
        second_scale = win._format_for(p_fix).scale
        saved_formats = load_formats(win.formats_path, win._xml_stem)
        disk_scale = saved_formats.get(key_fix)
        disk_scale = disk_scale.scale if disk_scale else None
        win._load_xml_path(str(XML_PATH))
        reload_scale = win._format_for(p_fix).scale
        check(
            editable_flag
            and first_scale == 0.5
            and second_scale == 0.25
            and disk_scale == 0.25
            and reload_scale == 0.25
            and p_fix.factor == orig_factor,
            "第 6 列系数写入 PointFormat.scale 持久化、可连续编辑且不污染 XML 默认系数",
        )

        # 遥控表（EB90 和 Modbus）表头与结果列完整显示不截断
        from PySide6.QtGui import QFontMetrics
        from PySide6.QtWidgets import QAbstractItemDelegate, QLineEdit

        def yk_columns_fit(tag: str) -> bool:
            for col in range(win.table.columnCount() - 1):
                hdr_item = win.table.horizontalHeaderItem(col)
                if hdr_item is None:
                    continue
                w = win.table.columnWidth(col)
                if QFontMetrics(hdr_item.font()).horizontalAdvance(hdr_item.text()) + 22 > w:
                    return False
                for r in range(win.table.rowCount()):
                    it = win.table.item(r, col)
                    if it is not None and it.text() and it.column() == col:
                        if win.table.rowSpan(r, col) > 1:
                            continue
                        if QFontMetrics(it.font()).horizontalAdvance(it.text()) + 18 > w:
                            return False
            return True

        win.protocol_mode = "eb90"
        win._load_xml_path(str(XML_PATH))
        for g in win.device.groups.values():
            if g.kind == "YK":
                g.last_result = 0x81
                g.last_time = "12:34:56"
        win.category = "YK"
        win._populate_category("YK")
        eb_yk_ok = yk_columns_fit("eb") and win.table.horizontalScrollBar().maximum() == 0

        win.protocol_combo.setCurrentIndex(win.protocol_combo.findData("modbus"))
        win._load_modbus_xml_path(str(MODBUS_XML_PATH))
        for reg in win.modbus_model.coils.values():
            if reg.category == "遥控":
                reg.last_result = 0x81
                reg.last_time = "12:34:56"
        win.category = "YK"
        win._populate_category("YK")
        mb_yk_ok = yk_columns_fit("mb") and win.table.horizontalScrollBar().maximum() == 0
        check(
            eb_yk_ok and mb_yk_ok,
            "EB90 和 Modbus 遥控表头、失败(0x81)结果与时间均完整显示无需横向滚动",
        )
        win.protocol_combo.setCurrentIndex(win.protocol_combo.findData("eb90"))
        win._load_xml_path(str(XML_PATH))

        # 电池参数 / Modbus 参数：遥测与定值分标签，名称/系数/配置值三列
        if not (win.modbus_model.holding or win.modbus_model.coils):
            win.modbus_model.load_xml(str(MODBUS_XML_PATH))
        bdlg = BatteryConfigDialog(
            win,
            win.battery_model.config,
            win.device,
            win._battery_default_values(),
            win._formats,
        )
        bdlg.show()
        mdlg = ModbusConfigDialog(win, win.modbus_model)
        mdlg.show()
        app.processEvents()

        def find_table_row(table, name_substr: str) -> int:
            for r in range(table.rowCount()):
                item = table.item(r, 0)
                if item is not None and name_substr in item.text():
                    return r
            return -1

        eb_yc_table = bdlg.tables["YC"]
        eb_fix_table = bdlg.tables["FIX"]
        eb_coef_row = find_table_row(eb_yc_table, "电池电压")
        eb_fix_row = find_table_row(eb_fix_table, "活化放电截止电压")
        mb_yc_idx = -1
        mb_fix_idx = -1
        for r in range(mdlg.tables["遥测"].rowCount()):
            if "电池组1电压" in mdlg.tables["遥测"].item(r, 0).text():
                mb_yc_idx = r
                break
        for r in range(mdlg.tables["定值"].rowCount()):
            if "活化截止电压" in mdlg.tables["定值"].item(r, 0).text():
                mb_fix_idx = r
                break
        check(
            [bdlg.tab_widget.tabText(i) for i in range(bdlg.tab_widget.count())]
            == ["遥测", "定值"]
            and [mdlg.tab_widget.tabText(i) for i in range(mdlg.tab_widget.count())]
            == ["遥测", "定值"]
            and all(
                [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
                == ["名称", "系数", "配置值"]
                for t in list(bdlg.tables.values()) + list(mdlg.tables.values())
            )
            and eb_coef_row >= 0
            and eb_yc_table.item(eb_coef_row, 1).text() == "0.001"
            and eb_fix_row >= 0
            and eb_fix_table.item(eb_fix_row, 1).text() == "1"
            and mb_yc_idx >= 0
            and mdlg.tables["遥测"].item(mb_yc_idx, 1).text() == "0.001"
            and mb_fix_idx >= 0
            and mdlg.tables["定值"].item(mb_fix_idx, 1).text() == "0.01"
            and abs(float(mdlg.tables["定值"].item(mb_fix_idx, 2).text()) - 23.0)
            < 1e-6,
            "电池参数与 Modbus 参数均分遥测/定值标签并显示系数列（0.001/1/0.01）",
        )

        def editor_aligned(table, row: int, col: int) -> bool:
            idx = table.model().index(row, col)
            table.setCurrentIndex(idx)
            table.editItem(table.item(row, col))
            app.processEvents()
            r = table.visualRect(idx)
            eds = [
                ch for ch in table.viewport().children()
                if isinstance(ch, QLineEdit) and ch.isVisible()
            ]
            ok = False
            for ed in eds:
                if (
                    abs(ed.x() - r.x()) <= 1
                    and abs(ed.y() - r.y()) <= 1
                    and abs(ed.width() - r.width()) <= 1
                    and abs(ed.height() - r.height()) <= 1
                ):
                    ok = True
                table.closeEditor(ed, QAbstractItemDelegate.EndEditHint.NoHint)
            app.processEvents()
            return ok

        bdlg_ok = editor_aligned(eb_yc_table, 0, 2)
        mdlg_ok = editor_aligned(mdlg.tables["遥测"], 0, 2)
        win.show()
        app.processEvents()
        win.category = "YC"
        win._populate_category("YC")
        app.processEvents()
        main_tbl_ok = editor_aligned(win.table, 0, 7)
        win.hide()
        app.processEvents()
        check(
            bdlg_ok and mdlg_ok and main_tbl_ok,
            "电池参数、Modbus 参数与主表行内编辑器与单元格重合无偏移",
        )
        bdlg.close()
        mdlg.close()

        # 运行日志中文提示与 TXT / Markdown / Word(.docx) 导出
        before_lines = len(win.event_view.toPlainText().splitlines())
        win._log("WARN", "测试警告消息")
        win._log("ERR", "测试错误消息")
        win._log("INFO", "测试信息消息")
        win._log("MODEL", "测试模型消息")
        win._log("SKIP", "测试跳过消息")
        win._log("SIM", "测试模拟消息")
        new_lines = win.event_view.toPlainText().splitlines()[before_lines:]
        check(
            len(new_lines) == 6
            and new_lines[0].endswith("] 警告 测试警告消息")
            and new_lines[1].endswith("] 错误 测试错误消息")
            and all(
                tag not in "".join(new_lines[2:])
                for tag in ("INFO", "WARN", "ERR", "MODEL", "SKIP", "SIM")
            )
            and not any(
                "INFO / WARN" in lb.text() for lb in win.findChildren(QLabel)
            ),
            "运行日志仅对警告/错误加中文前缀，其他日志无标签且移除英文提示行",
        )

        # 报文监视自动滚动到底无尾随空段落块
        from PySide6.QtGui import QTextCursor

        win._clear_frame_log()
        for i in range(20):
            win._log_frame(
                "RX" if i % 2 == 0 else "TX",
                f"EB 90 03 01 01 01 {i:02X}",
                None,
            )
        win.bottom_tabs.setCurrentIndex(0)
        app.processEvents()
        frame_doc = win.frame_view.document()
        frame_bar = win.frame_view.verticalScrollBar()
        end_cursor = QTextCursor(frame_doc)
        end_cursor.movePosition(QTextCursor.MoveOperation.End)
        check(
            frame_doc.blockCount() == 20
            and frame_doc.lastBlock().text().endswith(
                "EB 90 03 01 01 01 13"
            )
            and frame_bar.value() == frame_bar.maximum(),
            "报文监视自动滚动到底且末尾无多余空段落块",
        )

        import zipfile
        import xml.etree.ElementTree as ET

        with tempfile.TemporaryDirectory() as export_dir:
            edir = Path(export_dir)
            records = [
                {
                    "time": "10:00:00.000",
                    "tag": "RX",
                    "text": "EB 90 03 01 01 01 81",
                },
                {
                    "time": "10:00:00.100",
                    "tag": "TX",
                    "text": "EB 90 05 01 81 01 00 00 87",
                },
            ]
            for suffix in ("txt", "md", "docx"):
                getattr(win, f"_write_frames_{suffix}")(
                    str(edir / f"frames.{suffix}"), records, "EB 90"
                )
            log_text = "\n".join(
                [
                    "[10:00:00.000] 警告 测试警告消息",
                    "[10:00:00.100] 错误 测试错误消息",
                    "[10:00:00.200] 测试信息消息",
                ]
            )
            for suffix in ("txt", "md", "docx"):
                getattr(win, f"_write_events_{suffix}")(
                    str(edir / f"events.{suffix}"), log_text
                )
            f_txt = (edir / "frames.txt").read_text(encoding="utf-8-sig")
            f_md = (edir / "frames.md").read_text(encoding="utf-8")
            e_txt = (edir / "events.txt").read_text(encoding="utf-8")
            e_md = (edir / "events.md").read_text(encoding="utf-8")
            doc_contents = {}
            for name in ("frames.docx", "events.docx"):
                with zipfile.ZipFile(edir / name) as zf:
                    assert zf.testzip() is None
                    assert {
                        "[Content_Types].xml",
                        "_rels/.rels",
                        "word/document.xml",
                    } <= set(zf.namelist())
                    xml_text = zf.read("word/document.xml").decode("utf-8")
                    ET.fromstring(xml_text)
                    doc_contents[name] = xml_text
            frame_line = "[10:00:00.000] RX  EB 90 03 01 01 01 81"
            warn_line = "[10:00:00.000] 警告 测试警告消息"
            check(
                "充电机模拟器 报文记录" in f_txt
                and frame_line in f_txt
                and "# 充电机模拟器 报文记录" in f_md
                and frame_line in f_md
                and "| 时间 |" not in f_md
                and "警告 测试警告消息" in e_txt
                and "# 充电机模拟器 运行日志" in e_md
                and warn_line in e_md
                and "| 时间 |" not in e_md
                and "充电机模拟器 报文记录" in doc_contents["frames.docx"]
                and frame_line in doc_contents["frames.docx"]
                and '<w:color w:val="D70015"/>' in doc_contents["frames.docx"]
                and '<w:color w:val="0062CC"/>' in doc_contents["frames.docx"]
                and "<w:tbl" not in doc_contents["frames.docx"]
                and "充电机模拟器 运行日志" in doc_contents["events.docx"]
                and warn_line in doc_contents["events.docx"]
                and '<w:color w:val="B25000"/>' in doc_contents["events.docx"]
                and '<w:color w:val="D70015"/>' in doc_contents["events.docx"]
                and "<w:tbl" not in doc_contents["events.docx"],
                "报文与运行日志导出 TXT / Markdown / Word 均为逐行文本（非表格），Word 保留 RX/TX 与警告/错误颜色",
            )
        return True
    finally:
        for t in (
            win.battery_timer,
            win._port_scan_timer,
            win._reconnect_timer,
            win._rx_timeout_timer,
        ):
            t.stop()
        win.deleteLater()
        app.processEvents()
        temp_cfg_dir.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())