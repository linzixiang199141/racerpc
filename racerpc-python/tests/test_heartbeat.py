import socket
import unittest
from concurrent.futures import ThreadPoolExecutor

from racerpc import frame
from racerpc.client import Client, RpcError


def read_frame(peer):
    data = bytearray()
    while True:
        try:
            return frame.decode(data)[0]
        except frame.ShortReadError:
            chunk = peer.recv(4096)
            if not chunk:
                raise EOFError()
            data.extend(chunk)


class HeartbeatTest(unittest.TestCase):
    def test_stale_pong_expires_call_and_reconnects(self):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(3)
            client = Client(listener.getsockname(), auto_reconnect=True, reconnect_initial=0.01,
                            heartbeat_interval=0.05, heartbeat_timeout=0.25)
            self.addCleanup(client.close)
            with listener.accept()[0] as peer, ThreadPoolExecutor(1) as pool:
                peer.settimeout(2)
                first = read_frame(peer)
                self.assertEqual(frame.FRAME_HEARTBEAT_PING, first.frame_type)
                pong = frame.encode(frame.Frame(frame_type=frame.FRAME_HEARTBEAT_PONG,
                                                request_id=first.request_id))
                peer.sendall(pong)
                next_ping = read_frame(peer)
                self.assertNotEqual(first.request_id, next_ping.request_id)
                pending = pool.submit(client.call, "svc", "slow", [])
                self.assertEqual(frame.FRAME_REQUEST, read_frame(peer).frame_type)
                peer.sendall(pong)
                with self.assertRaises(RpcError):
                    pending.result(timeout=2)
            with listener.accept()[0] as recovered, ThreadPoolExecutor(1) as pool:
                recovered.settimeout(2)
                initial = read_frame(recovered)
                self.assertEqual(frame.FRAME_HEARTBEAT_PING, initial.frame_type)
                recovered.sendall(frame.encode(frame.Frame(frame_type=frame.FRAME_HEARTBEAT_PONG,
                                                           request_id=initial.request_id)))
                pending = pool.submit(client.call, "svc", "ok", [])
                while True:
                    f = read_frame(recovered)
                    if f.frame_type == frame.FRAME_REQUEST:
                        break
                    recovered.sendall(frame.encode(frame.Frame(frame_type=frame.FRAME_HEARTBEAT_PONG,
                                                               request_id=f.request_id)))
                recovered.sendall(frame.encode(frame.Frame(frame_type=frame.FRAME_RESPONSE,
                                                           request_id=f.request_id)))
                self.assertIsNone(pending.result(timeout=2))
