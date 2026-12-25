"""Modbus-RTU 帧编解码。

支持本工具需要的功能码：
    0x01 读线圈、0x03 读保持寄存器、0x05 写单线圈、0x06 写单寄存器
    0x0F 写多线圈、0x10 写多寄存器
"""

from __future__ import annotations

from dataclasses import dataclass

FIXED_FUNCS = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06}
VARIABLE_FUNCS = {0x0F, 0x10}


def crc16(data: bytes) -> int:
    """Modbus CRC16，多项式 0xA001，初值 0xFFFF。"""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def with_crc(data: bytes) -> bytes:
    crc = crc16(data)
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


@dataclass
class ModbusFrame:
    raw: bytes
    addr: int
    func: int
    data: bytes
    valid: bool = True
    error: str = ""

    def hex(self) -> str:
        return self.raw.hex(" ").upper()

    def summary(self) -> str:
        return (
            f"addr=0x{self.addr:02X} func=0x{self.func:02X} "
            f"data={self.data.hex(' ').upper()}"
        )


class ModbusCodec:
    @staticmethod
    def build(addr: int, func: int, data: bytes = b"") -> bytes:
        body = bytes((addr & 0xFF, func & 0xFF)) + bytes(data)
        return with_crc(body)

    @staticmethod
    def _frame_length(func: int, buf: bytearray) -> int | None:
        if func in FIXED_FUNCS:
            return 8
        if func in VARIABLE_FUNCS:
            if len(buf) < 7:
                return None
            return 9 + buf[6]
        return None

    @staticmethod
    def extract(buf: bytearray) -> list[ModbusFrame]:
        """从串口缓冲区提取 Modbus 帧。

        不完整帧保留等待；未知功能码或 CRC 错误只丢 1 字节重新同步，
        避免一次吞掉紧随其后的有效帧。残帧长时间未收齐的清理由上层超时处理。
        """
        frames: list[ModbusFrame] = []
        while buf:
            if len(buf) < 2:
                break

            addr, func = buf[0], buf[1]
            length = ModbusCodec._frame_length(func, buf)

            if length is None:
                if func in VARIABLE_FUNCS and len(buf) < 7:
                    # 变长帧连功能码/字节计数头部都没收齐，先等下一包
                    break
                # 未知功能码立即丢 1 字节重同步，不死等满 8 字节把队首卡死
                del buf[:1]
                frames.append(
                    ModbusFrame(
                        bytes((addr, func)),
                        addr,
                        func,
                        b"",
                        False,
                        "不支持的功能码",
                    )
                )
                continue

            if length > 256:
                # Modbus RTU 合法帧最大约 255 字节，字节计数异常时丢 1 字节重同步
                del buf[:1]
                continue

            if len(buf) < length:
                break

            raw = bytes(buf[:length])
            got = raw[-2] | (raw[-1] << 8)
            calc = crc16(raw[:-2])
            if got != calc:
                del buf[:1]
                frames.append(
                    ModbusFrame(
                        raw,
                        raw[0],
                        raw[1],
                        raw[2:-2],
                        False,
                        "CRC 错误",
                    )
                )
                continue

            del buf[:length]
            frames.append(
                ModbusFrame(raw, raw[0], raw[1], raw[2:-2], True, "")
            )
        return frames
