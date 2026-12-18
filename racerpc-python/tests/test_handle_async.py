"""handle 异步化测试，对齐 Go server/handle_async_test.go。

设计稿批次 6⑧：unary handle 异步化后，同连接多请求应并发执行 handler，
inflight 上限能真正触发背压，慢 handler 不阻塞同连接后续请求，handler 超时回 TIMEOUT。
"""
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
from racerpc.client import RpcError

SERVICE_KEY = "default/demo.EchoService:1.0.0"


def _safe_call(c, svc, mth):
    try:
        c.call(svc, mth, [EchoReq()], EchoResp())
    except Exception:
        pass


class _EchoHandler(srv_mod.Handler):
    def handle(self, param_types, param_bytes):
        req = EchoReq()
        req.ParseFromString(param_bytes[0])
        return EchoResp(message=req.message, **{"from": "py"})


class HandleAsyncTest(unittest.TestCase):
    def test_concurrent_inflight(self):
        """N 个 handler 各 sleep 200ms，并发总耗时 ≈ 200ms 而非 N×200ms。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(16)

        class _Slow(srv_mod.Handler):
            def handle(self, pt, pb):
                time.sleep(0.2)
                return EchoResp(message="ok")

        srv.register(SERVICE_KEY, "echo", _Slow())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                N = 5
                errs = []
                def _call():
                    try:
                        c.call(SERVICE_KEY, "echo", [EchoReq(message="c")], EchoResp())
                    except Exception as e:
                        errs.append(e)
                start = time.time()
                ts = [threading.Thread(target=_call, daemon=True) for _ in range(N)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(5)
                elapsed = time.time() - start
                self.assertEqual(errs, [], "calls failed: %r" % errs)
                # 串行模型 5×0.2=1.0s；异步并发应 < 0.6s
                self.assertLess(elapsed, 0.6, "not async: elapsed=%.2f" % elapsed)
            finally:
                c.close()
        finally:
            srv.shutdown(timeout=2.0)

    def test_inflight_limit(self):
        """上限 2，发 5 个慢请求，至少 3 个收到 LIMIT。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(2)
        gate = threading.Event()

        class _Gated(srv_mod.Handler):
            def handle(self, pt, pb):
                gate.wait(5)
                return EchoResp(message="ok")

        srv.register(SERVICE_KEY, "echo", _Gated())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                N = 5
                limit_cnt = [0]
                ok_cnt = [0]
                lock = threading.Lock()
                def _call():
                    try:
                        c.call(SERVICE_KEY, "echo", [EchoReq(message="x")], EchoResp())
                        with lock:
                            ok_cnt[0] += 1
                    except RpcError as e:
                        if "LIMIT" in (e.code or "") or "busy" in (e.args[1] if len(e.args) > 1 else ""):
                            with lock:
                                limit_cnt[0] += 1
                    except Exception:
                        pass
                ts = [threading.Thread(target=_call, daemon=True) for _ in range(N)]
                for t in ts:
                    t.start()
                time.sleep(0.3)
                gate.set()
                for t in ts:
                    t.join(5)
                self.assertGreaterEqual(limit_cnt[0], 3, "limitCnt=%d want >=3" % limit_cnt[0])
                self.assertLessEqual(ok_cnt[0], 2, "okCnt=%d want <=2" % ok_cnt[0])
            finally:
                c.close()
        finally:
            srv.shutdown(timeout=2.0)

    def test_slow_handler_no_block_next(self):
        """A sleep 500ms，B 立即返回，B 应在 200ms 内拿到响应。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(16)

        class _Slow(srv_mod.Handler):
            def handle(self, pt, pb):
                time.sleep(0.5)
                return EchoResp(message="slow")

        class _Fast(srv_mod.Handler):
            def handle(self, pt, pb):
                return EchoResp(message="fast")

        srv.register(SERVICE_KEY, "slow", _Slow())
        srv.register(SERVICE_KEY, "fast", _Fast())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                def _bg_slow():
                    try:
                        c.call(SERVICE_KEY, "slow", [EchoReq()], EchoResp())
                    except Exception:
                        pass
                threading.Thread(target=_bg_slow, daemon=True).start()
                time.sleep(0.05)
                start = time.time()
                resp = c.call(SERVICE_KEY, "fast", [EchoReq()], EchoResp())
                elapsed = time.time() - start
                self.assertEqual(resp.message, "fast")
                # 串行模型 fast 被 slow 阻塞 ~0.5s；异步应 < 0.2s
                self.assertLess(elapsed, 0.2, "fast blocked: elapsed=%.2f" % elapsed)
            finally:
                c.close()
        finally:
            srv.shutdown(timeout=2.0)

    def test_handler_timeout(self):
        """handler sleep 2s，handlerTimeout=200ms，client 应在 ~200ms 内收到 TIMEOUT。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(16)
        srv.set_handler_timeout(0.2)

        class _Stuck(srv_mod.Handler):
            def handle(self, pt, pb):
                time.sleep(2.0)
                return EchoResp(message="should-not-reach")

        srv.register(SERVICE_KEY, "echo", _Stuck())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                start = time.time()
                with self.assertRaises(RpcError) as cm:
                    c.call(SERVICE_KEY, "echo", [EchoReq(message="t")], EchoResp())
                elapsed = time.time() - start
                self.assertIn("TIMEOUT", cm.exception.code, "expect TIMEOUT, got %r" % cm.exception.code)
                self.assertLess(elapsed, 0.6, "timeout not fast: elapsed=%.2f" % elapsed)
            finally:
                c.close()
        finally:
            srv.shutdown(timeout=2.0)

    def test_default_inflight_cap(self):
        """不设 set_max_inflight 时默认 1024。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        self.assertEqual(srv._max_inflight, 1024, "default max_inflight=%r want 1024" % srv._max_inflight)

    def test_inflight_held_until_handler_done(self):
        """超时后 inflight 仍占用直到 handler 真正结束（批次 6⑧ 核验要点）：
        超时响应回写后 inflight >0（孤儿线程可见），handler 跑完后归零。
        防止慢 handler 超时孤儿在背压下不可见、无上限累积。"""
        srv = srv_mod.Server(("127.0.0.1", 0))
        srv.set_max_inflight(16)
        srv.set_handler_timeout(0.15)
        handler_done = threading.Event()

        class _Stuck(srv_mod.Handler):
            def handle(self, pt, pb):
                time.sleep(0.8)  # 远超 0.15s 超时
                handler_done.set()
                return EchoResp(message="late")

        srv.register(SERVICE_KEY, "echo", _Stuck())
        srv.start()
        try:
            host, port = srv.actual_addr()
            c = cli_mod.Client((host, port))
            try:
                threading.Thread(
                    target=lambda: _safe_call(c, SERVICE_KEY, "echo"), daemon=True).start()
                # 等超时响应已回写（>0.15s），handler 还在跑（0.8s 未到）
                time.sleep(0.3)
                self.assertGreater(srv.inflight(), 0,
                                   "inflight=0 after timeout, want >0 (orphan must be visible)")
                # 等 handler 真正结束
                self.assertTrue(handler_done.wait(2), "handler did not finish")
                # handler 结束后 inflight 归零
                deadline = time.time() + 1.0
                while time.time() < deadline and srv.inflight() > 0:
                    time.sleep(0.01)
                self.assertEqual(srv.inflight(), 0, "inflight not released after handler done")
            finally:
                c.close()
        finally:
            srv.shutdown(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
