"""基于 Registry 的集群客户端：服务发现 + 轮询负载均衡 + 连接池。
对齐 Go client.ClusterClient。
"""
import threading
import itertools

from . import client as cli_mod
from .registry import SubscribeOptions, AP


class ClusterClient:
    def __init__(self, registry, *, heartbeat_interval=cli_mod.DEFAULT_HEARTBEAT_INTERVAL,
                 heartbeat_timeout=cli_mod.DEFAULT_HEARTBEAT_TIMEOUT):
        self._registry = registry
        self._heartbeat_interval = heartbeat_interval
        self._heartbeat_timeout = heartbeat_timeout
        self._mu = threading.RLock()
        self._pools = {}        # service_key -> list[Client]
        self._instances = {}    # service_key -> list[InstanceInfo]
        self._rr = {}           # service_key -> itertools.cycle
        self._closed = False

    def subscribe(self, service_key):
        return self._registry.subscribe(
            service_key, SubscribeOptions(consistency_level=AP),
            lambda svc, insts: self._on_instances(svc, insts))

    def _on_instances(self, service_key, insts):
        with self._mu:
            insts = [i for i in insts if not i.transport_type or i.transport_type == "native"]
            old = self._pools.get(service_key, [])
            new_addr_set = {i.address() for i in insts}
            for cli in old:
                if self._addr_str(cli.addr) not in new_addr_set:
                    try:
                        cli.close()
                    except Exception:
                        pass
            existing = {self._addr_str(cli.addr): cli for cli in old}
            new_pool = []
            for ins in insts:
                cli = existing.get(ins.address())
                if cli is not None:
                    new_pool.append(cli)
                else:
                    try:
                        new_pool.append(cli_mod.Client((ins.host, ins.port), auto_reconnect=True,
                                                       heartbeat_interval=self._heartbeat_interval,
                                                       heartbeat_timeout=self._heartbeat_timeout))
                    except Exception:
                        continue
            self._pools[service_key] = new_pool
            self._instances[service_key] = list(insts)
            if new_pool:
                self._rr[service_key] = itertools.cycle(range(len(new_pool)))
            else:
                self._rr.pop(service_key, None)

    @staticmethod
    def _addr_str(addr):
        # Python Client.addr 是 (host, port) 元组
        if isinstance(addr, tuple):
            return "%s:%d" % addr
        return str(addr)

    def call(self, service_key, method_name, args, out=None):
        if self._closed:
            raise RuntimeError("cluster client closed")
        with self._mu:
            pool = self._pools.get(service_key, [])
            rr = self._rr.get(service_key)
        if not pool or rr is None:
            raise RuntimeError("no available instance for %s" % service_key)
        idx = next(rr)
        cli = pool[idx]
        if cli is None:
            raise RuntimeError("instance at index %d is nil for %s" % (idx, service_key))
        return cli.call(service_key, method_name, args, out)

    def close(self):
        self._closed = True
        with self._mu:
            for pool in self._pools.values():
                for cli in pool:
                    try:
                        cli.close()
                    except Exception:
                        pass
            self._pools.clear()
