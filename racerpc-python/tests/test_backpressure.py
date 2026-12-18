"""背压 + 优雅停机测试，对齐 Go server/backpressure_test.go。"""
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from echo_pb2 import EchoReq, EchoResp
from racerpc import client as cli_mod
from racerpc import server as srv_mod

SERVICE_KEY = "default/demo.EchoService:1.0.0"


class _EchoHandler(srv_mod.Handler):
    def handle(self, param_types, param_bytes):
        req = EchoReq()
        req.ParseFromString(param_bytes[0])
        return EchoResp(message=req.message, **{"from": "py"})


class BackpressureTest(unittest.TestCase):
    def test_inflight_semaphore(self):
        """max_inflight=2，第 3 次 acquire 失败；release 后恢复。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(2)
        self.assertTrue(srv._acquire_inflight())
        self.assertTrue(srv._acquire_inflight())
        self.assertFalse(srv._acquire_inflight())
        self.assertEqual(srv.inflight(), 2)
        srv._release_inflight()
        self.assertEqual(srv.inflight(), 1)
        self.assertTrue(srv._acquire_inflight())
        srv._release_inflight()
        srv._release_inflight()
        self.assertEqual(srv.inflight(), 0)

    def test_draining_rejects_acquire(self):
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(10)
        srv._draining = True
        self.assertFalse(srv._acquire_inflight())
        self.assertTrue(srv.is_draining())

    def test_graceful_shutdown_rejects_new(self):
        """Shutdown 后新请求失败。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.register(SERVICE_KEY, "echo", _EchoHandler())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                resp = c.call(SERVICE_KEY, "echo", [EchoReq(message="hi")], EchoResp())
                self.assertEqual(resp.message, "hi")
                drained = srv.shutdown(timeout=2.0)
                self.assertTrue(drained)
                # 停机后新请求应失败（连接被关或 NETWORK）
                with self.assertRaises(Exception):
                    c.call(SERVICE_KEY, "echo", [EchoReq(message="after")], EchoResp())
            finally:
                c.close()
        finally:
            if not srv._stopped:
                srv.stop()

    def test_shutdown_waits_inflight(self):
        """有在途请求时 Shutdown 阻塞，完成后归零返回。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        proceed = threading.Event()
        started = threading.Event()

        class _Slow(srv_mod.Handler):
            def handle(self, pt, pb):
                started.set()
                proceed.wait(5)
                return EchoResp(message="done")

        srv.register(SERVICE_KEY, "echo", _Slow())
        srv.start()
        host, port = srv.actual_addr()
        c = cli_mod.Client((host, port))

        def _call():
            try:
                c.call(SERVICE_KEY, "echo", [EchoReq(message="x")], EchoResp())
            except Exception:
                pass

        t = threading.Thread(target=_call, daemon=True)
        t.start()
        self.assertTrue(started.wait(2))
        self.assertEqual(srv.inflight(), 1)

        done = []
        def _shutdown():
            done.append(srv.shutdown(timeout=3.0))
        st = threading.Thread(target=_shutdown, daemon=True)
        st.start()
        # 200ms 内 Shutdown 不应返回
        st.join(0.2)
        self.assertTrue(st.is_alive(), "shutdown returned before drain")
        proceed.set()
        st.join(3)
        self.assertFalse(st.is_alive())
        self.assertTrue(done[0])
        c.close()


if __name__ == "__main__":
    unittest.main()
