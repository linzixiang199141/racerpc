// Package governance 提供 Go 侧限流、熔断、重试，与 Java racerpc-governance 语义对齐。
package governance

import (
	"sync"
	"sync/atomic"
	"time"
)

// TokenBucketRateLimiter 令牌桶限流，每个 key 独立桶。
// 算法与 Java TokenBucketRateLimiter 一致：记录上次补充时间与当前令牌数，
// tryAcquire 时按时间差补充令牌（上限 capacity）再扣减，原子操作保证线程安全。
type TokenBucketRateLimiter struct {
	capacity     int64
	refillPerSec int64
	buckets      sync.Map // key -> *bucket
}

type bucket struct {
	capacity     int64
	refillPerSec int64
	tokens       int64
	lastRefill   int64 // nano
	mu           sync.Mutex
}

// NewTokenBucketRateLimiter capacity=桶容量，refillPerSec=每秒补充令牌数。
func NewTokenBucketRateLimiter(capacity, refillPerSec int64) *TokenBucketRateLimiter {
	return &TokenBucketRateLimiter{capacity: capacity, refillPerSec: refillPerSec}
}

// TryAcquire 尝试获取 permits 个令牌，成功返回 true。
func (r *TokenBucketRateLimiter) TryAcquire(key string, permits int) bool {
	v, _ := r.buckets.LoadOrStore(key, &bucket{
		capacity:     r.capacity,
		refillPerSec: r.refillPerSec,
		tokens:       r.capacity,
		lastRefill:   time.Now().UnixNano(),
	})
	b := v.(*bucket)
	b.refill()
	for {
		cur := atomic.LoadInt64(&b.tokens)
		if cur < int64(permits) {
			return false
		}
		if atomic.CompareAndSwapInt64(&b.tokens, cur, cur-int64(permits)) {
			return true
		}
	}
}

func (b *bucket) refill() {
	now := time.Now().UnixNano()
	b.mu.Lock()
	last := b.lastRefill
	elapsed := now - last
	if elapsed <= 0 {
		b.mu.Unlock()
		return
	}
	add := (elapsed * b.refillPerSec) / int64(time.Second)
	if add <= 0 {
		b.mu.Unlock()
		return
	}
	// 推进 lastRefillNanos，只有一个 goroutine 能补充
	b.lastRefill = now
	cur := atomic.LoadInt64(&b.tokens)
	var newTokens int64 = cur + add
	if newTokens > b.capacity {
		newTokens = b.capacity
	}
	atomic.StoreInt64(&b.tokens, newTokens)
	b.mu.Unlock()
}
