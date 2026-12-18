"""Frame codec：与 Java DefaultFrameCodec / Go frame 逐字节一致。

布局（大端，34B 头）：
  magic(4) | version(1) | frameType(1) | serializeType(1) | compressType(1)
  | consistencyLevel(1) | reserved(1) | streamId(4) | requestId(8)
  | sequence(4) | bodyLength(4) | attachLength(4)
  | body | attachments
magic = 0x52414345 (ASCII "RACE")。
"""
import struct

MAGIC = 0x52414345
VERSION = 1
HEADER_LENGTH = 34

# FrameType 与 Java FrameType 一致
FRAME_REQUEST = 1
FRAME_RESPONSE = 2
FRAME_STREAM_OPEN = 3
FRAME_STREAM_DATA = 4
FRAME_STREAM_CLOSE = 5
FRAME_STREAM_RST = 6
FRAME_HEARTBEAT_PING = 7
FRAME_HEARTBEAT_PONG = 8

SERIALIZE_PROTOBUF = 1
CONSISTENCY_AP = 1


class Frame:
    __slots__ = ("version", "frame_type", "serialize_type", "compress_type",
                 "consistency_level", "stream_id", "request_id", "sequence",
                 "body", "attachments")

    def __init__(self, frame_type=FRAME_REQUEST, serialize_type=SERIALIZE_PROTOBUF,
                 consistency_level=CONSISTENCY_AP, stream_id=0, request_id=0,
                 sequence=0, body=b"", attachments=None, version=VERSION,
                 compress_type=0):
        self.version = version
        self.frame_type = frame_type
        self.serialize_type = serialize_type
        self.compress_type = compress_type
        self.consistency_level = consistency_level
        self.stream_id = stream_id
        self.request_id = request_id
        self.sequence = sequence
        self.body = body or b""
        self.attachments = attachments or {}

    def __repr__(self):
        return (f"Frame(type={self.frame_type}, req={self.request_id}, "
                f"bodyLen={len(self.body)})")


def encode(frame: Frame) -> bytes:
    body = frame.body or b""
    attach_bytes = _encode_attachments(frame.attachments)
    header = struct.pack(
        ">IBBBBBBIQiII",
        MAGIC,
        frame.version,
        frame.frame_type,
        frame.serialize_type,
        frame.compress_type,
        frame.consistency_level,
        0,  # reserved
        frame.stream_id & 0xFFFFFFFF,
        frame.request_id & 0xFFFFFFFFFFFFFFFF,
        frame.sequence & 0xFFFFFFFF,
        len(body),
        len(attach_bytes),
    )
    return header + body + attach_bytes


class ShortReadError(Exception):
    """字节不足以构成一个完整帧（半包）。"""


class MagicMismatchError(Exception):
    """magic 不匹配，连接应关闭以重置帧边界。"""


def decode(buf: bytes):
    """从 buf 解码一个完整帧。返回 (Frame, consumed_bytes)。
    半包抛 ShortReadError；magic 不匹配抛 MagicMismatchError。"""
    if len(buf) < HEADER_LENGTH:
        raise ShortReadError()
    magic = struct.unpack(">I", buf[0:4])[0]
    if magic != MAGIC:
        raise MagicMismatchError(f"expected 0x{MAGIC:x} got 0x{magic:x}")
    (_magic, version, frame_type, serialize_type, compress_type,
     consistency_level, _reserved, stream_id, request_id, sequence,
     body_len, attach_len) = struct.unpack(">IBBBBBBIqiII", buf[:HEADER_LENGTH])
    total = HEADER_LENGTH + body_len + attach_len
    if len(buf) < total:
        raise ShortReadError()
    body = buf[HEADER_LENGTH:HEADER_LENGTH + body_len]
    attach_bytes = buf[HEADER_LENGTH + body_len:total]
    attachments = _decode_attachments(attach_bytes)
    f = Frame(
        version=version,
        frame_type=frame_type,
        serialize_type=serialize_type,
        compress_type=compress_type,
        consistency_level=consistency_level,
        stream_id=stream_id,
        request_id=request_id,
        sequence=sequence,
        body=body,
        attachments=attachments,
    )
    return f, total


def _encode_attachments(m):
    if not m:
        return b""
    out = struct.pack(">H", len(m))
    for k, v in m.items():
        kb = k.encode("utf-8")
        vb = (v or "").encode("utf-8")
        out += struct.pack(">H", len(kb)) + kb
        out += struct.pack(">I", len(vb)) + vb
    return out


def _decode_attachments(b):
    m = {}
    if not b:
        return m
    if len(b) < 2:
        return m
    count = struct.unpack(">H", b[0:2])[0]
    off = 2
    for _ in range(count):
        if off + 2 > len(b):
            break
        klen = struct.unpack(">H", b[off:off + 2])[0]
        off += 2
        k = b[off:off + klen].decode("utf-8")
        off += klen
        if off + 4 > len(b):
            break
        vlen = struct.unpack(">I", b[off:off + 4])[0]
        off += 4
        v = b[off:off + vlen].decode("utf-8")
        off += vlen
        m[k] = v
    return m
