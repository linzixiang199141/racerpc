"""Python SDK 自闭环：Python server + Python client，证明 frame/wire/client/server 链路通。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from echo_pb2 import EchoReq, EchoResp
from racerpc import client as cli_mod
from racerpc import server as srv_mod

SERVICE_KEY = "default/demo.EchoService:1.0.0"


class _Handler(srv_mod.Handler):
    def handle(self, param_types, param_bytes):
        req = EchoReq()
        req.ParseFromString(param_bytes[0])
        return EchoResp(message=req.message, **{"from": "py-server"})


class SelfLoopTest(unittest.TestCase):
    def test_py_unary_self_loop(self):
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.register(SERVICE_KEY, "echo", _Handler())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                resp = c.call(SERVICE_KEY, "echo", [EchoReq(message="hi-py")], EchoResp())
                self.assertEqual("hi-py", resp.message)
                self.assertEqual("py-server", getattr(resp, "from"))
            finally:
                c.close()
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
