package registry

import (
	"sync"
	"testing"
)

func TestStaticRegisterAndList(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()
	inst := InstanceInfo{ServiceKey: "svc", Host: "127.0.0.1", Port: 8080, Weight: 1}
	if err := r.Register(inst, DefaultRegisterOptions()); err != nil {
		t.Fatalf("register: %v", err)
	}
	list := r.List("svc")
	if len(list) != 1 {
		t.Fatalf("expect 1 instance, got %d", len(list))
	}
	if list[0].Address() != "127.0.0.1:8080" {
		t.Fatalf("unexpected address %s", list[0].Address())
	}
}

func TestStaticDedupOnRegister(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()
	inst := InstanceInfo{ServiceKey: "svc", Host: "127.0.0.1", Port: 8080}
	_ = r.Register(inst, DefaultRegisterOptions())
	_ = r.Register(inst, DefaultRegisterOptions())
	if got := len(r.List("svc")); got != 1 {
		t.Fatalf("expect dedup to 1, got %d", got)
	}
}

func TestStaticUnregister(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()
	inst := InstanceInfo{ServiceKey: "svc", Host: "127.0.0.1", Port: 8080}
	_ = r.Register(inst, DefaultRegisterOptions())
	_ = r.Unregister(inst)
	if got := len(r.List("svc")); got != 0 {
		t.Fatalf("expect 0 after unregister, got %d", got)
	}
}

func TestStaticListFallbackEmpty(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()
	list := r.List("not-exist")
	if list == nil || len(list) != 0 {
		t.Fatalf("expect non-nil empty slice, got %v", list)
	}
}

func TestStaticSubscribeNotify(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()

	var (
		mu       sync.Mutex
		notified [][]InstanceInfo
	)
	listener := func(serviceKey string, instances []InstanceInfo) {
		mu.Lock()
		defer mu.Unlock()
		notified = append(notified, copyInstances(instances))
	}

	// 订阅时无实例，不应回调
	_ = r.Subscribe("svc", SubscribeOptions{AP}, listener)

	// 注册触发通知
	_ = r.Register(InstanceInfo{ServiceKey: "svc", Host: "h1", Port: 1}, DefaultRegisterOptions())
	_ = r.Register(InstanceInfo{ServiceKey: "svc", Host: "h2", Port: 2}, DefaultRegisterOptions())

	mu.Lock()
	defer mu.Unlock()
	// 应收到 2 次通知（每次 register 一次）
	if len(notified) != 2 {
		t.Fatalf("expect 2 notifications, got %d", len(notified))
	}
	if len(notified[0]) != 1 || notified[0][0].Host != "h1" {
		t.Fatalf("first notify wrong: %v", notified[0])
	}
	if len(notified[1]) != 2 {
		t.Fatalf("second notify should have 2 instances: %v", notified[1])
	}
}

func TestStaticSubscribeExistingNotify(t *testing.T) {
	r := NewStaticRegistry()
	defer r.Close()
	// 先注册再订阅，订阅时应立即收到当前实例
	_ = r.Register(InstanceInfo{ServiceKey: "svc", Host: "h1", Port: 1}, DefaultRegisterOptions())

	var (
		mu       sync.Mutex
		received []InstanceInfo
	)
	_ = r.Subscribe("svc", SubscribeOptions{AP}, func(serviceKey string, instances []InstanceInfo) {
		mu.Lock()
		defer mu.Unlock()
		received = copyInstances(instances)
	})

	mu.Lock()
	defer mu.Unlock()
	if len(received) != 1 || received[0].Host != "h1" {
		t.Fatalf("expect immediate notify of existing 1 instance, got %v", received)
	}
}
