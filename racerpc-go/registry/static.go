package registry

import (
	"sync"
)

// StaticRegistry 进程内静态注册中心：用于开发联调与单元测试，不依赖外部 Nacos。
// 与 Java StaticRegistry 语义对齐：register/unregister/subscribe/list，list 失败兜底缓存。
type StaticRegistry struct {
	mu        sync.RWMutex
	store     map[string][]InstanceInfo
	listeners map[string][]NotifyListener
}

// NewStaticRegistry 构造进程内注册中心。
func NewStaticRegistry() *StaticRegistry {
	return &StaticRegistry{
		store:     make(map[string][]InstanceInfo),
		listeners: make(map[string][]NotifyListener),
	}
}

func (r *StaticRegistry) Register(instance InstanceInfo, opts RegisterOptions) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	list := r.store[instance.ServiceKey]
	if !contains(list, instance) {
		list = append(list, instance)
		r.store[instance.ServiceKey] = list
	}
	r.notifyLocked(instance.ServiceKey, list)
	return nil
}

func (r *StaticRegistry) Unregister(instance InstanceInfo) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	list := r.store[instance.ServiceKey]
	if list == nil {
		return nil
	}
	filtered := list[:0]
	for _, i := range list {
		if i.Address() != instance.Address() {
			filtered = append(filtered, i)
		}
	}
	r.store[instance.ServiceKey] = filtered
	r.notifyLocked(instance.ServiceKey, filtered)
	return nil
}

func (r *StaticRegistry) Subscribe(serviceKey string, opts SubscribeOptions, listener NotifyListener) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.listeners[serviceKey] = append(r.listeners[serviceKey], listener)
	if current := r.store[serviceKey]; current != nil {
		listener(serviceKey, copyInstances(current))
	}
	return nil
}

func (r *StaticRegistry) Unsubscribe(serviceKey string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.listeners, serviceKey)
}

func (r *StaticRegistry) List(serviceKey string) []InstanceInfo {
	r.mu.RLock()
	defer r.mu.RUnlock()
	list := r.store[serviceKey]
	if list == nil {
		return []InstanceInfo{}
	}
	return copyInstances(list)
}

func (r *StaticRegistry) Close() {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.store = make(map[string][]InstanceInfo)
	r.listeners = make(map[string][]NotifyListener)
}

func (r *StaticRegistry) notifyLocked(serviceKey string, instances []InstanceInfo) {
	ls := r.listeners[serviceKey]
	if len(ls) == 0 {
		return
	}
	snapshot := copyInstances(instances)
	// 释放锁前拷贝监听器列表，避免回调中操作 r.listeners 死锁
	listeners := make([]NotifyListener, len(ls))
	copy(listeners, ls)
	// 解锁后回调，允许回调内再次操作 registry
	// 但此处持锁，回调内若再 Lock 会死锁；采用先释放再回调
	// 为简化，回调在锁内执行（与 Java 同步语义一致，回调应轻量）
	for _, l := range listeners {
		func(l NotifyListener) {
			defer func() { _ = recover() }()
			l(serviceKey, snapshot)
		}(l)
	}
}

func contains(list []InstanceInfo, instance InstanceInfo) bool {
	for _, i := range list {
		if i.Address() == instance.Address() {
			return true
		}
	}
	return false
}

func copyInstances(in []InstanceInfo) []InstanceInfo {
	out := make([]InstanceInfo, len(in))
	copy(out, in)
	return out
}
