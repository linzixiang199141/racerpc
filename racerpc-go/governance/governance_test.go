package governance

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"google.golang.org/protobuf/proto"
)

// 令牌桶：容量2，前两次成功第三次拒绝（与 Java GovernanceIntegrationTest 语义一致）。
func TestTokenBucketRejectsWhenExhausted(t *testing.T) {
	rl := NewTokenBucketRateLimiter(2, 1) // 容量2，每秒补1（测试瞬时不动用补充）
	if !rl.TryAcquire("svc", 1) {
		t.Fatal("first acquire should succeed")
	}
	if !rl.TryAcquire("svc", 1) {
		t.Fatal("second acquire should succeed")
	}
	if rl.TryAcquire("svc", 1) {
		t.Fatal("third acquire should be rejected (bucket exhausted)")
	}
}

// 令牌桶补充：等待足够时间后令牌恢复。
func TestTokenBucketRefills(t *testing.T) {
	rl := NewTokenBucketRateLimiter(1, 1000) // 容量1，每秒补1000
	rl.TryAcquire("svc", 1)
	// 等补充（>1ms 即可补 1 个）
	time.Sleep(5 * time.Millisecond)
	if !rl.TryAcquire("svc", 1) {
		t.Fatal("should refill after wait")
	}
}

// 熔断：连续失败达阈值 → OPEN → 短路；冷却后 HALF_OPEN 放行探测；成功 → CLOSED。
func TestCircuitBreakerOpenAndRecover(t *testing.T) {
	cb := NewSlidingWindowCircuitBreaker(0.5, time.Second, 100*time.Millisecond, 2)
	key := "svc"

	// 2 次失败，错误率 100% ≥ 0.5 且 total≥minRequests → OPEN
	cb.OnError(key, 1)
	if cb.State(key) != StateClosed {
		t.Fatalf("after 1 error should still closed, got %v", cb.State(key))
	}
	cb.OnError(key, 1)
	if cb.State(key) != StateOpen {
		t.Fatalf("after 2 errors should be open, got %v", cb.State(key))
	}
	// OPEN 时短路
	if cb.AllowRequest(key) {
		t.Fatal("should reject when open")
	}
	// 等冷却
	time.Sleep(120 * time.Millisecond)
	// 转 HALF_OPEN，放行探测
	if !cb.AllowRequest(key) {
		t.Fatal("should allow probe after cooldown")
	}
	if cb.State(key) != StateHalfOpen {
		t.Fatalf("should be half-open after probe allowed, got %v", cb.State(key))
	}
	// 探测成功 → CLOSED
	cb.OnSuccess(key, 1)
	if cb.State(key) != StateClosed {
		t.Fatalf("should be closed after probe success, got %v", cb.State(key))
	}
}

// 熔断 HALF_OPEN 探测失败 → 重回 OPEN。
func TestCircuitBreakerHalfOpenFailReopens(t *testing.T) {
	cb := NewSlidingWindowCircuitBreaker(0.5, time.Second, 50*time.Millisecond, 1)
	key := "svc"
	cb.OnError(key, 1) // OPEN
	time.Sleep(60 * time.Millisecond)
	cb.AllowRequest(key) // HALF_OPEN
	cb.OnError(key, 1)   // 探测失败
	if cb.State(key) != StateOpen {
		t.Fatalf("should reopen after probe fail, got %v", cb.State(key))
	}
}

// 重试：首次失败，重试成功（failover）。
func TestRetrySucceedsOnRetry(t *testing.T) {
	var calls int32
	call := func(ctx context.Context, out proto.Message) error {
		n := atomic.AddInt32(&calls, 1)
		if n == 1 {
			return errors.New("transient")
		}
		return nil
	}
	opts := CallOptions{Timeout: time.Second, Retries: 2, RetryInterval: time.Millisecond}
	err := InvokeWithGovernance(context.Background(), "svc", opts, call, nil)
	if err != nil {
		t.Fatalf("expected success, got %v", err)
	}
	if atomic.LoadInt32(&calls) != 2 {
		t.Fatalf("expected 2 calls, got %d", calls)
	}
}

// 重试：全部失败，返回最后错误。
func TestRetryExhausted(t *testing.T) {
	call := func(ctx context.Context, out proto.Message) error {
		return errors.New("always fail")
	}
	opts := CallOptions{Timeout: time.Second, Retries: 1, RetryInterval: time.Millisecond}
	err := InvokeWithGovernance(context.Background(), "svc", opts, call, nil)
	if err == nil {
		t.Fatal("expected error after retries exhausted")
	}
}

// 熔断 + 重试组合：开路时直接短路，不发起调用。
func TestInvokeShortCircuitsOnOpenCircuit(t *testing.T) {
	cb := NewSlidingWindowCircuitBreaker(0.5, time.Second, time.Hour, 1)
	cb.OnError("svc", 1) // OPEN（cooldown 1h 不会自动恢复）
	var calls int32
	call := func(ctx context.Context, out proto.Message) error {
		atomic.AddInt32(&calls, 1)
		return nil
	}
	opts := CallOptions{Timeout: time.Second, Retries: 3, CircuitBreaker: cb}
	err := InvokeWithGovernance(context.Background(), "svc", opts, call, nil)
	if err == nil {
		t.Fatal("expected circuit-open error")
	}
	if atomic.LoadInt32(&calls) != 0 {
		t.Fatalf("expected 0 calls when circuit open, got %d", calls)
	}
}
