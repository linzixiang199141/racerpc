'use strict';

const { test } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const protobuf = require('protobufjs');

const { Server } = require('../server/server.js');
const { Client } = require('../client/client.js');

const SERVICE_KEY = 'default/demo.EchoService:1.0.0';
const root = protobuf.loadSync(path.join(__dirname, '..', 'demo', 'echo.proto'));
const EchoReq = root.lookupType('demo.EchoReq');
const EchoResp = root.lookupType('demo.EchoResp');

// inflight semaphore：maxInflight=2，第 3 次 acquire 失败；release 后恢复。
test('node inflight semaphore', () => {
  const srv = new Server();
  srv.setMaxInflight(2);
  assert.ok(srv._acquireInflight());
  assert.ok(srv._acquireInflight());
  assert.ok(!srv._acquireInflight());
  assert.strictEqual(srv.inflight(), 2);
  srv._releaseInflight();
  assert.strictEqual(srv.inflight(), 1);
  assert.ok(srv._acquireInflight());
  srv._releaseInflight();
  srv._releaseInflight();
  assert.strictEqual(srv.inflight(), 0);
});

// draining 时 acquire 失败。
test('node draining rejects acquire', () => {
  const srv = new Server();
  srv.setMaxInflight(10);
  srv._draining = true;
  assert.ok(!srv._acquireInflight());
  assert.ok(srv.isDraining());
});

// 优雅停机：Shutdown 后新请求失败。
test('node graceful shutdown rejects new', async () => {
  const srv = new Server();
  srv.register(SERVICE_KEY, 'echo', async (pt, pb) => {
    const req = EchoReq.decode(pb[0]);
    return EchoResp.create({ message: req.message, from: 'node' });
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const r1 = await c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: 'hi' })], EchoResp);
    assert.strictEqual(r1.message, 'hi');
    const drained = await srv.shutdown(2000);
    assert.ok(drained);
    await assert.rejects(
      c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: 'after' })], EchoResp));
    c.close();
  } finally {
    if (!srv._stopped) srv.stop();
  }
});

// Shutdown 等在途归零：有在途时阻塞，完成后归零返回。
test('node shutdown waits inflight', async () => {
  const srv = new Server();
  let proceed;
  const gate = new Promise((r) => { proceed = r; });
  let started = false;
  srv.register(SERVICE_KEY, 'echo', async (pt, pb) => {
    started = true;
    await gate;
    return EchoResp.create({ message: 'done' });
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  const addr = srv.actualAddr();
  const c = new Client([addr.host, addr.port]);
  const inflightP = c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: 'x' })], EchoResp)
    .catch(() => {});
  // 等 handler 进入（占 inflight）
  await new Promise((r) => setTimeout(r, 50));
  assert.strictEqual(srv.inflight(), 1);

  const shutdownP = srv.shutdown(3000);
  // 200ms 内 shutdown 不应 resolve
  const settled = await Promise.race([
    shutdownP.then(() => true),
    new Promise((r) => setTimeout(() => r(false), 200)),
  ]);
  assert.strictEqual(settled, false, 'shutdown resolved before drain');
  proceed();
  const drained = await shutdownP;
  assert.ok(drained);
  await inflightP;
  c.close();
});
