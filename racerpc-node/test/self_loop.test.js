'use strict';

const { test } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const protobuf = require('protobufjs');

const { Server } = require('../server/server.js');
const { Client, RpcError } = require('../client/client.js');

const SERVICE_KEY = 'default/demo.EchoService:1.0.0';

const root = protobuf.loadSync(path.join(__dirname, '..', 'demo', 'echo.proto'));
const EchoReq = root.lookupType('demo.EchoReq');
const EchoResp = root.lookupType('demo.EchoResp');

test('node unary self loop', async () => {
  const srv = new Server();
  srv.register(SERVICE_KEY, 'echo', async (paramTypes, paramBytes) => {
    const req = EchoReq.decode(paramBytes[0]);
    return EchoResp.create({ message: req.message, from: 'node-server' });
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const resp = await c.call(SERVICE_KEY, 'echo',
      [EchoReq.create({ message: 'hi-node' })], EchoResp);
    assert.strictEqual(resp.message, 'hi-node');
    assert.strictEqual(resp.from, 'node-server');
    c.close();
  } finally {
    srv.stop();
  }
});

test('node server returns LIMIT when rate limited', async () => {
  const srv = new Server();
  srv.register(SERVICE_KEY, 'echo', async () => EchoResp.create({ message: 'ok' }));
  let calls = 0;
  srv.setRateLimiter(() => { calls++; return calls <= 1; });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const r1 = await c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: 'a' })], EchoResp);
    assert.strictEqual(r1.message, 'ok');
    await assert.rejects(
      c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: 'b' })], EchoResp),
      (err) => err.code === 'LIMIT'
    );
    c.close();
  } finally {
    srv.stop();
  }
});
