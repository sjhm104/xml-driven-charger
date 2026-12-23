"""核心自测：不需要串口和 DTU。

用法：
    .venv\\Scripts\\python.exe selftest.py
"""

from __future__ import annotations

from pathlib import Path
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
from app.device_model import DeviceModel, Point, format_hex, parse_hex
from app.fault_injector import FaultConfig, FaultInjector
from app.frame_codec import FrameCodec
from app.point_format import PointFormat
from app.point_format_store import load_formats, point_key, save_formats
from app.protocol_engine import ProtocolEngine
from app.protocol_defaults import apply_group_defaults, defaults_for_xml
from app.preset_store import apply_preset, collect_preset, load_preset, save_preset
from app.modbus_codec import ModbusCodec, crc16
from app.modbus_engine import ModbusEngine
from app.modbus_model import ModbusModel, apply_modbus_snapshot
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


def main() -> int:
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
    check(
        fmt.encode_eng(100.0, 1, 0.01) == parse_hex("64"),
        "1 字节电量系数过大时回退原始值",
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
    win.battery_timer.stop()
    win._port_scan_timer.stop()
    win._reconnect_timer.stop()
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

        # 窗口可见且当前表格有 Modbus 行时切回 EB90，不得因行规格混用崩溃
        win.category = "YX"
        win._populate_category("YX")
        win.show()
        app.processEvents()
        win.protocol_combo.setCurrentIndex(win.protocol_combo.findData("eb90"))
        app.processEvents()
        check(
            win.protocol_mode == "eb90"
            and not win.device.groups
            and all(not cb.isChecked() for cb in win.yx_checkboxes.values()),
            "窗口可见且有 Modbus 行时切回 EB90 不崩溃且无残留勾选",
        )
        win.hide()

        # 对话框可正常构建
        bdlg = BatteryConfigDialog(win, win.battery_model.config, win.device)
        mdlg = ModbusConfigDialog(win, win.modbus_model)
        check(bdlg.ok_btn.property("accent") == "primary" and mdlg.table.columnCount() == 2, "参数对话框正常构建")
        bdlg.close()
        mdlg.close()
        return True
    finally:
        win.battery_timer.stop()
        win._port_scan_timer.stop()
        win._reconnect_timer.stop()
        win.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    raise SystemExit(main())