# RaceRPC（飞驿）批次 6⑨：Java 背压上限 + handler 超时对齐

> 目标：Java server 背压 inflight 上限与 handler 超时对齐 Go/Python（批次 6⑧），灰度方案第 9 节就绪度表"Java 待补上限"项完成。
> 状态：设计稿（待评审 → TDD → 实现）

---

## 1. 现状盘点

**Java 已有**（`racerpc-java/.../RpcServer.java`）：
- `inFlight` AtomicInteger 计数 + `getInFlight()`——**有计数无上限**，背压缺失。
- `draining` 摘流拒绝（回 NETWORK）。
- `businessExecutor` 固定线程池（`max(4, cpu*2)` 线程）——handleFrame 在业务线程跑，**不阻塞 IO EventLoop**。文档第 146 行"每请求一 Thread"描述与现状不符，实际已是固定线程池，本次同步修正文档。

**Java 缺失**：
- inflight 上限（溢出无背压，对齐 Go/Python 默认 1024）。
- handler 超时（慢 handler 占线程池线程，无超时回 TIMEOUT，对齐 Go/Python 默认 10s）。

## 2. 设计

### 2.1 inflight 上限

`RpcServer` 加 `maxInflight` 字段（默认 1024）+ `setMaxInflight(int)`（<=0 不限，对齐 Go/Python）。`handleFrame` 入口 draining 判断后加背压判断：
- `maxInflight > 0 && inFlight.get() >= maxInflight` → 回写 `LIMIT: server busy`，不进 handler，不 increment inFlight。
- 通过则 `inFlight.incrementAndGet()`，handler 完成后 `finally decrementAndGet()`（已有逻辑保留）。

inflight 上限与业务线程池关系：线程池 `max(4, cpu*2)` 远小于 1024，正常情况线程池先满（任务排队）。inflight 计的是"已派发未完成"，含排队中的任务。上限 1024 防雪崩，线程池大小决定实际并发度。两者不冲突。

### 2.2 handler 超时

`RpcServer` 加 `handlerTimeoutMs` 字段（默认 10000，对齐 Go/Python 10s）+ `setHandlerTimeout(long ms)`（<=0 不限）。

handleFrame 跑 handler 时用 `Future` + 超时：
```
Future<?> f = businessExecutor.submit(() -> invoke handler);
try { f.get(handlerTimeoutMs, MS); }
catch (TimeoutException) { 回 TIMEOUT; f.cancel(true); }
```

但 `businessExecutor` 已在 `getFrameProcessor`/`start` 里直接 `execute`（非 submit）。需重构：handleFrame 内部把 invoker.invoke 包成 `submit` + `get(timeout)`。或在 handleFrame 内用独立 ScheduledExecutor。

**关键问题**：`f.cancel(true)` 只能中断 handler 线程（若 handler 响应中断），不能强杀——与 Go/Python 相同限制。handler 占用的 inflight 在其真正结束时释放（线程池任务结束），不是超时回响应时。这与 Go/Python 6⑧ 修复后的语义一致：超时孤儿线程仍占 inflight，背压可见。

**线程池选择**：复用现有 `businessExecutor`（固定线程池）submit Future。超时用 `f.get(timeout)`。cancel(true) 中断。inflight 在 Future 任务（包装的 handler）的 finally 释放。

### 2.3 超时与 inflight 释放的协调（对齐 6⑧ 核验要点）

Java 结构与 Go 类似：
- handleFrame 外层 inflight acquire/release。
- 内层 submit 一个任务跑 invoker.invoke。
- 超时时回 TIMEOUT 响应，但 inflight 释放移到内层任务的 finally（handler 真正结束时）。
- 用 `handlerStarted` 标志区分早退路径（外层释放）与进入内层（内层释放）。

Java 用 `FutureTask` + `AtomicBoolean released` 协调幂等。

### 2.4 流式路径

`handleStreamOpen` 走 `streamServiceMap`，已有独立线程模型（StreamSender）。本次只对齐 unary（FrameType.REQUEST）。流式 inflight 已计入（handleFrame 入口 increment），上限同样适用——draining 已对 REQUEST+STREAM_OPEN 拒绝，背压判断也对齐：STREAM_OPEN 走 inflight 上限，溢出回 LIMIT。

## 3. 测试计划（TDD）

1. **`testInflightLimit`**：maxInflight=2，发 5 个慢请求，≥3 个收 LIMIT。
2. **`testDefaultInflightCap`**：不设 setMaxInflight 时默认 1024。
3. **`testHandlerTimeout`**：handler sleep 2s，handlerTimeout=200ms，client ~200ms 收 TIMEOUT。
4. **`testInflightHeldUntilHandlerDone`**：handler sleep 800ms、timeout 150ms，超时响应回写后 inflight>0，handler 结束后归零（对齐 6⑧ 核验要点）。
5. **`testNoTimeoutBackwardCompat`**：handlerTimeout=0（不限）时慢 handler 正常跑完（无超时）。

## 4. 风险

| 风险 | 缓解 |
|------|------|
| 业务线程池 fixed pool，超时任务占线程 | inflight 上限兜底；handler 应响应中断 |
| `f.cancel(true)` 对不响应中断的 handler 无效 | 与 Go/Python 同限制，文档要求 handler 尊重中断；inflight 在任务结束释放 |
| 现有 `businessExecutor.execute` 改 `submit` 影响 | submit 是 execute 的超集，行为兼容 |

## 5. 文档同步

`docs/灰度上线方案.md` 第 131 行就绪度表 Java 列改 ✅；第 146 行"每请求一 Thread"描述修正为"已有固定线程池，本次补 inflight 上限 + handler 超时"。

`docs/IntegrationGuide.md` 补批次 6⑨ 交付记录。
