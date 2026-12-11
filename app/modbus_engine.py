"""Modbus-RTU 从站协议引擎。"""

from __future__ import annotations

from app.modbus_codec import ModbusCodec, ModbusFrame
from app.modbus_model import ModbusModel

BROADCAST_ADDRESSES = {0x00, 0xF0}


def _be16(data: bytes, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


class ModbusEngine:
    def __init__(self, model: ModbusModel) -> None:
        self.model = model
        self.last_note = ""
        self.last_command: tuple[int, bool] | None = None
        self.last_config_write: tuple[int, int] | None = None

    @staticmethod
    def _exception(addr: int, func: int, code: int) -> bytes:
        return ModbusCodec.build(addr, func | 0x80, bytes((code,)))

    def handle(self, frame: ModbusFrame) -> bytes | None:
        self.last_note = ""
        self.last_command = None
        self.last_config_write = None

        if not frame.valid:
            self.last_note = frame.error or "无效帧"
            return None

        addr = frame.addr
        func = frame.func
        broadcast = addr in BROADCAST_ADDRESSES

        if not broadcast and addr != self.model.address:
            self.last_note = (
                f"地址不匹配: 0x{addr:02X} != 0x{self.model.address:02X}"
            )
            return None

        if func in (0x01, 0x03):
            if broadcast:
                self.last_note = "广播读不回复"
                return None
            return self._handle_read(addr, func, frame.data)

        if func in (0x05, 0x06, 0x0F, 0x10):
            response = self._handle_write(addr, func, frame.data)
            if broadcast:
                self.last_note = "广播写已执行，不回复"
                return None
            return response

        self.last_note = f"不支持的功能码 0x{func:02X}"
        if broadcast:
            return None
        return self._exception(addr, func, 0x01)

    def _handle_read(self, addr: int, func: int, data: bytes) -> bytes:
        if len(data) < 4:
            return self._exception(addr, func, 0x03)
        start = _be16(data, 0)
        quantity = _be16(data, 2)

        if func == 0x01:
            if quantity < 1 or quantity > 2000:
                return self._exception(addr, func, 0x03)
            try:
                bits = self.model.read_coils(start, quantity)
            except ValueError as exc:
                self.last_note = str(exc)
                return self._exception(addr, func, 0x02)
            if self.model.coil_word_mode and quantity % 16 == 0:
                # 上海版：每 16 个状态位按一个 16 位字返回，高字节在前
                payload = bytearray()
                for offset in range(0, quantity, 16):
                    chunk = bits[offset : offset + 16]
                    word = 0
                    for index, value in enumerate(chunk):
                        if value:
                            word |= 1 << index
                    payload.extend(word.to_bytes(2, "big"))
                self.last_note = f"读状态字 {quantity} 位（16 位字）"
                return ModbusCodec.build(
                    addr, func, bytes((len(payload),)) + bytes(payload)
                )

            byte_count = (quantity + 7) // 8
            payload = bytearray(byte_count)
            for index, value in enumerate(bits):
                if value:
                    payload[index // 8] |= 1 << (index % 8)
            self.last_note = f"读线圈 {quantity} 位"
            return ModbusCodec.build(
                addr, func, bytes((byte_count,)) + bytes(payload)
            )

        if quantity < 1 or quantity > 125:
            return self._exception(addr, func, 0x03)
        try:
            values = self.model.read_holding(start, quantity)
        except ValueError as exc:
            self.last_note = str(exc)
            return self._exception(addr, func, 0x02)
        payload = b"".join(value.to_bytes(2, "big") for value in values)
        self.last_note = f"读保持寄存器 {quantity} 个"
        return ModbusCodec.build(
            addr, func, bytes((len(payload),)) + payload
        )

    def _handle_write(self, addr: int, func: int, data: bytes) -> bytes | None:
        if func == 0x05:
            if len(data) < 4:
                return self._exception(addr, func, 0x03)
            register = _be16(data, 0)
            value = _be16(data, 2)
            if value not in (0x0000, 0xFF00):
                return self._exception(addr, func, 0x03)
            try:
                self.model.write_coil(register, value == 0xFF00)
            except ValueError as exc:
                self.last_note = str(exc)
                return self._exception(addr, func, 0x02)
            self.last_command = self.model.last_command
            self.last_note = f"写线圈 0x{register:04X}"
            return ModbusCodec.build(addr, func, data[:4])

        if func == 0x06:
            if len(data) < 4:
                return self._exception(addr, func, 0x03)
            register = _be16(data, 0)
            value = _be16(data, 2)
            if register == 0x5001 and not 1 <= value <= 247:
                return self._exception(addr, func, 0x03)
            try:
                self.model.write_holding(register, value)
            except ValueError as exc:
                self.last_note = str(exc)
                return self._exception(addr, func, 0x02)
            self.last_config_write = (register, value)
            self.last_note = f"写寄存器 0x{register:04X} = {value}"
            response_addr = addr
            if register == 0x5001:
                self.model.address = value
                response_addr = value
                self.last_note = f"从站地址改为 0x{value:02X}"
            return ModbusCodec.build(response_addr, func, data[:4])

        if func == 0x0F:
            if len(data) < 5:
                return self._exception(addr, func, 0x03)
            start = _be16(data, 0)
            quantity = _be16(data, 2)
            byte_count = data[4]
            if (
                quantity < 1
                or quantity > 1968
                or byte_count != (quantity + 7) // 8
                or len(data) < 5 + byte_count
            ):
                return self._exception(addr, func, 0x03)
            payload = data[5 : 5 + byte_count]
            try:
                for index in range(quantity):
                    value = bool(payload[index // 8] & (1 << (index % 8)))
                    self.model.write_coil(start + index, value)
            except ValueError as exc:
                self.last_note = str(exc)
                return self._exception(addr, func, 0x02)
            self.last_note = f"写多线圈 {quantity} 位"
            return ModbusCodec.build(addr, func, data[:4])

        if func == 0x10:
            if len(data) < 5:
                return self._exception(addr, func, 0x03)
            start = _be16(data, 0)
            quantity = _be16(data, 2)
            byte_count = data[4]
            if (
                quantity < 1
                or quantity > 123
                or byte_count != quantity * 2
                or len(data) < 5 + byte_count
            ):
                return self._exception(addr, func, 0x03)
            payload = data[5 : 5 + byte_count]
            try:
                for index in range(quantity):
                    value = _be16(payload, index * 2)
                    self.model.write_holding(start + index, value)
            except ValueError as exc:
                self.last_note = str(exc)
                return self._exception(addr, func, 0x02)
            self.last_note = f"写多寄存器 {quantity} 个"
            return ModbusCodec.build(addr, func, data[:4])

        return None
