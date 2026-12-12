"""Bio-Rad .pcrd / .pltd / .prcl 容器解密（ZipCrypto）。

Bio-Rad CFX Manager / CFX Maestro 保存的实验文件是一个单条目 ZIP：
条目用传统 PKWARE（ZipCrypto）加密，口令是软件内部的固定常量。
本模块自行实现解密，不依赖任何第三方 zip 库。
"""

from __future__ import annotations

import struct
import zlib

# Bio-Rad 软件内部固定口令（标准模式；Security Edition 文件例外）
DEFAULT_PASSWORD = b"SecureCompressDecompressKeyiQ5V4Files!!##$$"

_CRC_TABLE = [0] * 256
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE[_i] = _c


def _crc32_byte(ch: int, crc: int) -> int:
    """ZipCrypto 需要的 CRC 原语（单字节、无预反转），与 binascii.crc32 不同。"""
    return (crc >> 8) ^ _CRC_TABLE[(crc ^ ch) & 0xFF]


def _decrypt(data: bytes, password: bytes) -> bytes:
    key0, key1, key2 = 0x12345678, 0x23456789, 0x34567890

    def update(c: int) -> None:
        nonlocal key0, key1, key2
        key0 = _crc32_byte(c, key0)
        key1 = (key1 + (key0 & 0xFF)) & 0xFFFFFFFF
        key1 = (key1 * 134775813 + 1) & 0xFFFFFFFF
        key2 = _crc32_byte((key1 >> 24) & 0xFF, key2)

    for p in password:
        update(p)

    out = bytearray(len(data))
    for i, c in enumerate(data):
        k = key2 | 2
        c ^= ((k * (k ^ 1)) >> 8) & 0xFF
        update(c)
        out[i] = c
    return bytes(out)


class PcrdError(Exception):
    pass


def _find_entry(raw: bytes):
    """定位单条目 ZIP 的数据区，返回 (name, method, crc, csize, usize, data_start, encrypted)。"""
    # 优先用中央目录（权威），回退到本地文件头
    ci = raw.rfind(b"PK\x01\x02")
    if ci >= 0 and ci + 46 <= len(raw):
        (_sig, _vm, _vn, flag, method, _t, _d, crc, csize, usize,
         nlen, elen, _clen, _disk, _ia, _ea, lho) = struct.unpack("<IHHHHHHIIIHHHHHII", raw[ci:ci + 46])
        name = raw[ci + 46:ci + 46 + nlen].decode("utf-8", "replace")
    else:
        lho = raw.find(b"PK\x03\x04")
        if lho < 0:
            raise PcrdError("不是有效的 ZIP/PCrD 文件")
        (_sig, _vn, flag, method, _t, _d, crc, csize, usize,
         nlen, elen) = struct.unpack("<IHHHHHIIIHH", raw[lho:lho + 30])
        name = raw[lho + 30:lho + 30 + nlen].decode("utf-8", "replace")

    lh = raw.find(b"PK\x03\x04", max(0, lho - 4))
    if lh < 0:
        raise PcrdError("找不到本地文件头")
    (_s, _v, _f, lmethod, _t2, _d2, _c2, _cs, _us, lnl, lel) = struct.unpack("<IHHHHHIIIHH", raw[lh:lh + 30])
    data_start = lh + 30 + lnl + lel
    if csize in (0, 0xFFFFFFFF):
        csize = _cs
    encrypted = bool(flag & 0x1)
    return name, method, crc, csize, usize, data_start, encrypted


def extract_payload(path_or_bytes, password: bytes = DEFAULT_PASSWORD) -> bytes:
    """解密并解压 .pcrd 内部 XML，返回 bytes。"""
    raw = path_or_bytes
    if isinstance(raw, str):
        with open(raw, "rb") as fh:
            raw = fh.read()

    name, method, crc, csize, usize, start, encrypted = _find_entry(raw)
    blob = raw[start:start + csize]

    if encrypted:
        plain = _decrypt(blob, password)[12:]  # 去掉 12 字节加密头
    else:
        plain = blob

    if method in (8, 9):
        try:
            d = zlib.decompressobj(-15)
            payload = d.decompress(plain) + d.flush()
        except zlib.error as exc:
            raise PcrdError(
                "解密失败（口令不匹配或文件已损坏）。\n"
                "如果不是标准模式保存的文件（如 Security Edition / 设置了文件打开密码），"
                "请先在 CFX Manager 中“另存为”普通 .pcrd 再导入。"
            ) from exc
    elif method == 0:
        payload = plain
    else:
        raise PcrdError(f"不支持的压缩方式：{method}")

    if crc:
        check = zlib.crc32(payload) & 0xFFFFFFFF
        if check != crc:
            raise PcrdError("CRC 校验失败，文件可能已损坏")
    return payload
