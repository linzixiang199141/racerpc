"""Frame golden 字节测试：Python 编码必须与 Java/Go 同一常量一致。
GOLDEN_HEX 同时嵌入三端（Java FrameGoldenTest / Go GoldenHex / 此处），
任一侧改协议布局都被另两侧捕获。
"""
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from racerpc import frame

GOLDEN_HEX = (
    "52414345010101000100000012341122334455667788000000070000000a00000014"
    "68656c6c6f2d626f6479000100077472616365496400000005742d303031"
)


def _golden_frame():
    return frame.Frame(
        frame_type=frame.FRAME_REQUEST,
        serialize_type=frame.SERIALIZE_PROTOBUF,
        consistency_level=frame.CONSISTENCY_AP,
        stream_id=0x1234,
        request_id=0x1122334455667788,
        sequence=7,
        body=b"hello-body",
        attachments={"traceId": "t-001"},
    )


class FrameGoldenTest(unittest.TestCase):
    def test_golden_hex_matches(self):
        enc = frame.encode(_golden_frame())
        self.assertEqual(GOLDEN_HEX, enc.hex(),
                         "Python frame bytes != golden (also in Java/Go)")

    def test_golden_round_trip(self):
        enc = frame.encode(_golden_frame())
        f, consumed = frame.decode(enc)
        self.assertEqual(consumed, len(enc))
        self.assertEqual(frame.FRAME_REQUEST, f.frame_type)
        self.assertEqual(0x1234, f.stream_id)
        self.assertEqual(0x1122334455667788, f.request_id)
        self.assertEqual(b"hello-body", f.body)
        self.assertEqual({"traceId": "t-001"}, f.attachments)

    def test_short_read(self):
        with self.assertRaises(frame.ShortReadError):
            frame.decode(b"\x52\x41\x43")

    def test_magic_mismatch(self):
        with self.assertRaises(frame.MagicMismatchError):
            frame.decode(b"\x00" * 40)


if __name__ == "__main__":
    unittest.main()
