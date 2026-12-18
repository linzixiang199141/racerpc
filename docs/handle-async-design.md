# RaceRPC（飞驿）批次 6⑧：Server handle 异步化设计

> 目标：让背压（inflight 上限）端到端生效，慢 handler 不阻塞同连接后续请求。
> 适用范围：Go / Python server。Java 走 Netty EventLoop + 业务线程池已异步，Node 单线程 event loop 天然非阻塞，不在本次范围。
> 状态：设计稿（待评审 → TDD → 实现）

---

## 1. 背景与问题

当前 Go `serve(conn)` 与 Python `_serve(conn)` 在 read loop 里**同步**调用 `handle`/`_handle_unary`：

```
for { read frame → handle(conn, f) → 写回响应 → 读下一帧 }
```

后果：
1. **单连接 inflight 恒为 1**：handler 执行期间不再读帧，inflight 计数永远到不了上限，背压 `acquireInflight` 形同虚设。灰度上线方案第 9 节列的"背压端到端不生效"根因在此。
2. **慢 handler 阻塞同连接所有请求**：一个 handler sleep 1s，同连接后续请求排队 1s 才被读取（head-of-line blocking）。
3. **摘流/限流判断与 handler 执行耦合**：摘流判断在 handle 入口，handler 慢 → 摘流生效晚。

流式（stream/bidi）当前是 `go s.handleStream` / `go s.handleBidiStream` / Python `threading.Thread`——已经异步。问题集中在 **unary 路径**。

## 2. 目标与非目标

**目标**
- 同连接多请求可并发执行 handler，inflight 上限能真正触发背压。
- 慢 handler 不阻塞同连接后续请求的读取与处理。
- 摘流（draining）/限流/背压判断仍在 dispatch 线程做，快路径不被 handler 拖慢。
- conn 写串行化，多 handler 并发回写不交错帧字节。

**非目标**
- 不改协议、不改 wire 格式。
- 不引入请求级超时（超时已在 client 侧 CallCtx 实现，server 侧 handler 超时属另一推进项）。
- 不改流式路径（已异步）。

## 3. 设计

### 3.1 Go server

`serve` 的 read loop 只做 **decode + dispatch**，unary 不再同步调 `handle`，改为：

```
for {
  read → decode →
  switch f.Type {
    case STREAM_OPEN/DATA/CLOSE: // 流式，保持现有 go s.handleStream 等
    default: // unary
      if 摘流/背压判断 reject { 同步写拒绝响应（快路径，不异步）; continue }
      acquireInflight()
      go s.handleAsync(conn, f)   // handler 异步
  }
}
```

`handleAsync` = 现有 `handle` 的 handler 执行 + 写回部分，但：
- 摘流/背压/限流**已在上层 dispatch 完成**，`handleAsync` 不重复判断（避免锁竞争）。
- `defer releaseInflight()` 移到 `handleAsync`，确保 inflight 在 handler 真正完成时才释放——这是背压生效的关键。
- 写回用 **per-conn write lock** 串行化（`connMu` 或新增 `writeMu`），避免两个 handler 并发 `conn.Write` 交错帧字节。

conn 写串行化方案：Server 维护 `conns map[net.Conn]*connState`，`connState` 内含 `writeMu sync.Mutex`。拒绝响应、handler 响应、流式帧统一走 `writeFrame(conn, f)` → `Lock` → `Write`。

摘流判断在 dispatch 线程做：`if s.IsDraining() { 写拒绝; continue }`——快路径，不进 handler。

背压判断：`if !s.acquireInflight() { 写拒绝; continue }`——快路径。

inflight 释放时机从"dispatch 同步路径下 handle 返回时"改为"handleAsync 返回时"。这是唯一语义变更点，需测试覆盖。

### 3.2 Python server

对称改动：`_serve` 的 read loop 同步调 `_handle_unary` 改为 dispatch 后 `threading.Thread(target=self._handle_unary, ...).start()`。摘流/背压判断在 `_serve` 线程做，handler 执行 + 写回在 worker 线程。`_inflight` 释放移到 worker 线程的 `finally`。conn 写用现有 `conn_lock`（已是 per-conn）。

Python 线程开销大，但本框架 Python SDK 定位是参考实现/轻量场景，可接受。生产压测走 Go/Java。

### 3.3 流式路径

不动。流式已异步（`go s.handleStream` / `threading.Thread`）。但流式帧 DATA/CLOSE 的 conn 写也要走 `writeFrame`（per-conn write lock），避免与异步 unary 响应交错——检查现有实现是否已串行，未串行则统一收口。

### 3.4 conn 关闭语义

`Shutdown` / `DisconnectAll` 关 conn 时，in-flight 的 handler 仍可能尝试 `conn.Write`，会报 broken pipe——已有 `try/except` 或忽略错误处理。需测试覆盖：DisconnectAll 后 in-flight handler 不 panic、写失败被吞。

## 4. 风险与权衡

| 风险 | 缓解 |
|------|------|
| handler 并发改全局并发，inflight 上限可能瞬间打满 | inflight 上限本就是为此设计；上限可配，默认保守 |
| per-conn 写锁竞争 | 单 conn 写串行是正确性要求，竞争可接受；多 conn 互不干扰 |
| handler panic 不被 recover 导致 goroutine 泄漏 | `handleAsync` 入口加 `defer recover`，记日志，release inflight |
| Python 线程数膨胀 | 框架定位轻量；背压上限本身限制并发线程数 |
| 请求乱序响应 | 帧带 RequestID，client 按 id 匹配，乱序无影响（已验证） |

## 5. 测试计划（TDD）

先写测试再实现：

1. **`TestServerConcurrentInflight`**（Go）：单连接连续发 N 个请求，handler sleep 200ms。异步化前：总耗时 ≈ N×200ms，inflight 峰值 1；异步化后：总耗时 ≈ 200ms（并发），inflight 峰值 = min(N, 上限)。
2. **`TestServerInflightLimit`**（Go）：inflight 上限设 2，发 5 个请求，断言有 3 个收到 LIMIT 拒绝。
3. **`TestServerSlowHandlerNoBlockNext`**（Go）：handler A sleep 500ms，handler B 立即返回。同连接先发 A 后发 B，断言 B 在 100ms 内拿到响应（不被 A 阻塞）。
4. **`TestServerDrainingRejectsFast`**（Go）：draining 状态下发请求，断言 50ms 内收到 NETWORK 拒绝（不被 in-flight handler 阻塞）。
5. **`TestServerHandlerPanicNoLeak`**（Go）：handler panic，断言 inflight 已释放、连接存活。
6. Python 对应 3 个测试。

## 6. 灰度门禁

本项是灰度方案第 9 节"handle 异步化"——架构级最后一项，背压端到端生效的前置。完成后 P2/P4 背压门禁才真正成立。

## 7. 评审决策（已确认）

1. **inflight 默认上限改为 1024**：现状 Go `maxInflight` / Python `_max_inflight` 默认 `0`（不限），背压形同虚设除 dispatch 同步外还有这第二层根因。异步化后若仍默认 0，背压照样不触发。决策：默认 1024（Netty/Dubbo 常见量级，留足正常余量，挡雪崩），`SetMaxInflight` 仍可覆盖。**这是行为变更**，需在 IntegrationGuide 与灰度方案记入，老用户若依赖"不限"需显式 `SetMaxInflight(0)`。
2. **server 侧 handler 超时**：做。dispatch 启动 handler 时带 `context.WithTimeout(handlerTimeout)`，超时 server 已回 `TIMEOUT` 响应（对齐 Java `RpcErrorCode.TIMEOUT` 与 client `CallCtx` 语义），handler 协程收到 `ctx.Done()` 应中止——用户 handler 需尊重 ctx（文档明示）。默认 10s（对齐 client `DefaultCallTimeout`），可配。
3. **Python 改 `ThreadPoolExecutor`**：`_serve` 的 unary dispatch 提交到有界 `ThreadPoolExecutor`（`max_workers = inflight 上限`，队列 `maxsize = inflight 上限`）。队列满 → dispatch 线程快速失败回 `LIMIT: server busy`（背压自然传导，不阻塞 read loop）。流式路径当前裸 `threading.Thread`，本次一并向 Executor 收口（避免线程模型分裂）。Executor 在 `Server.__init__` 创建，`shutdown` 时 `executor.shutdown(wait=True)` 优雅等待 in-flight。

### 7.1 超时语义细化

Go goroutine 无法强制 kill，超时语义需小心：

- dispatch 线程：`ctx, cancel := context.WithTimeout(s.ctx, s.handlerTimeout)`；起 handler 协程跑用户 handler；主协程 `select { case <-handlerDone: 写正常响应; case <-ctx.Done(): 写 TIMEOUT }`。
- handler 协程即便超时仍在跑，记日志，**inflight 在它真正结束时才 release**（不是超时回响应时）。否则计数泄漏。
- 若 handler 永不返回且不尊重 ctx，inflight 永久占用 → 背压最终打满 → 全连接被挡。已知限制，缓解：文档要求 handler 必须尊重 ctx；inflight 上限本身是兜底（打满后新请求 LIMIT 拒绝，避免雪崩扩散）。后续可加"超时后强占释放"策略，本次不做。
- Python 同理：worker 线程跑 handler，主逻辑用 `threading.Event.wait(timeout)` 判超时，超时回 TIMEOUT；worker 仍在跑，inflight 在其 `finally` 释放。Python 也无法强杀线程，限制相同。

### 7.2 测试计划补充

原 6 个测试基础上新增：
7. **`TestServerHandlerTimeout`**（Go）：handler sleep 2s，handlerTimeout 设 200ms，断言 client 收到 `TIMEOUT` 响应、200ms 内返回、inflight 在 handler 跑完后归零（用 `InFlight()` 轮询）。
8. **`TestServerInflightReleasedOnTimeout`**（Go）：handler 不尊重 ctx 永久 sleep，发 1 个请求触发超时后，再发 N 个请求断言 inflight 仍能正确计入（验证超时后 inflight 不提前释放、也不永久泄漏——靠 handler 最终被 ctx 中断或测试用可控 handler）。
9. Python 对应超时测试 1 个。

---

## 评审通过后实施顺序

1. TDD：写测试 6 个（Go 5 + Python 1 起）→ 跑确认全红（符合预期）。
2. Go 实现：抽 `writeFrame`/`handleAsync`，改 `serve` dispatch。
3. Python 实现：`_serve` 改 dispatch + worker 线程。
4. 自验：全包测试 PASS，30× 稳定性。
5. verification agent 独立核验。
6. 补 IntegrationGuide 批次 6⑧ 交付记录。
