"""令牌桶限流，每个 key 独立桶。

算法与 Java TokenBucketRateLimiter / Go TokenBucketRateLimiter 一致：
记录上次补充时间与当前令牌数，try_acquire 时按时间差补充令牌（上限 capacity）
再扣减。线程安全通过锁保护。
"""
import threading
import time


class _Bucket:
    __slots__ = ("capacity", "refill_per_sec", "tokens", "last_refill", "mu")

    def __init__(self, capacity, refill_per_sec):
        self.capacity = capacity
        self.refill_per_sec = refill_per_sec
        self.tokens = capacity
        self.last_refill = time.monotonic()
        self.mu = threading.Lock()


class TokenBucketRateLimiter:
    def __init__(self, capacity, refill_per_sec):
        self.capacity = capacity
        self.refill_per_sec = refill_per_sec
        self._buckets = {}
        self._lock = threading.Lock()

    def _bucket_of(self, key):
        with self._lock:
            b = self._buckets.get(key)
            if b is None:
                b = _Bucket(self.capacity, self.refill_per_sec)
                self._buckets[key] = b
            return b

    def try_acquire(self, key, permits=1):
        """尝试获取 permits 个令牌，成功返回 True。"""
        b = self._bucket_of(key)
        with b.mu:
            self._refill_locked(b)
            if b.tokens < permits:
                return False
            b.tokens -= permits
            return True

    @staticmethod
    def _refill_locked(b):
        now = time.monotonic()
        elapsed = now - b.last_refill
        if elapsed <= 0:
            return
        add = int(elapsed * b.refill_per_sec)
        if add <= 0:
            return
        b.last_refill = now
        new_tokens = b.tokens + add
        if new_tokens > b.capacity:
            new_tokens = b.capacity
        b.tokens = new_tokens
