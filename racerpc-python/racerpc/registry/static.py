"""进程内静态注册中心：开发联调用，不依赖外部 Nacos。
与 Java StaticRegistry / Go StaticRegistry 语义对齐。
"""
import threading

from .base import (
    Registry, InstanceInfo, RegisterOptions, SubscribeOptions,
    default_register_options, AP,
)


class StaticRegistry(Registry):
    def __init__(self):
        self._mu = threading.RLock()
        self._store = {}          # service_key -> list[InstanceInfo]
        self._listeners = {}      # service_key -> list[listener]

    def register(self, instance, opts=None):
        if opts is None:
            opts = default_register_options()
        with self._mu:
            lst = self._store.setdefault(instance.service_key, [])
            if not self._contains(lst, instance):
                lst.append(instance)
            self._notify_locked(instance.service_key, lst)

    def unregister(self, instance):
        with self._mu:
            lst = self._store.get(instance.service_key)
            if not lst:
                return
            filtered = [i for i in lst if i.address() != instance.address()]
            self._store[instance.service_key] = filtered
            self._notify_locked(instance.service_key, filtered)

    def subscribe(self, service_key, opts, listener):
        with self._mu:
            self._listeners.setdefault(service_key, []).append(listener)
            current = self._store.get(service_key)
            if current:
                listener(service_key, list(current))

    def unsubscribe(self, service_key):
        with self._mu:
            self._listeners.pop(service_key, None)

    def list(self, service_key):
        with self._mu:
            lst = self._store.get(service_key)
            if not lst:
                return []
            return list(lst)

    def close(self):
        with self._mu:
            self._store.clear()
            self._listeners.clear()

    def _notify_locked(self, service_key, instances):
        ls = self._listeners.get(service_key)
        if not ls:
            return
        snapshot = list(instances)
        listeners = list(ls)
        # 回调在锁内执行（与 Java/Go 同步语义一致，回调应轻量）
        for l in listeners:
            try:
                l(service_key, snapshot)
            except Exception:
                pass

    @staticmethod
    def _contains(lst, instance):
        for i in lst:
            if i.address() == instance.address():
                return True
        return False
