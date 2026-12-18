'use strict';

const { test } = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const protobuf = require('protobufjs');

const { Server, recvAsync } = require('../server/server.js');
const { Client } = require('../client/client.js');

const SERVICE_KEY = 'default/demo.EchoService:1.0.0';

const root = protobuf.loadSync(path.join(__dirname, '..', 'demo', 'echo.proto'));
const EchoReq = root.lookupType('demo.EchoReq');
const EchoResp = root.lookupType('demo.EchoResp');

// bidi echo：server 把收到的每条消息 echo 回 client。
test('node bidi self loop', async () => {
  const srv = new Server();
  srv.registerBidiStream(SERVICE_KEY, 'bidiEcho', {
    newMsg: () => EchoReq.create(),
    handle: async (recv, sender) => {
      while (true) {
        const msg = await recvAsync(recv);
        if (msg === null) break; // client CloseSend
        sender.send(EchoResp.create({ message: msg.message, from: 'bidi-echo' }));
      }
      sender.close();
    },
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const bs = await c.invokeBidiStream(SERVICE_KEY, 'bidiEcho', [], () => EchoResp.create());
    const msgs = ['m1', 'm2', 'm3'];
    for (const m of msgs) {
      bs.send(EchoReq.create({ message: m }));
      const resp = await bs.recv();
      assert.strictEqual(resp.message, m);
      assert.strictEqual(resp.from, 'bidi-echo');
    }
    bs.closeSend();
    const tail = await bs.recv();
    assert.strictEqual(tail, null); // EOF
    c.close();
  } finally {
    srv.stop();
  }
});

// client-streaming：client 发 3 条后 CloseSend，server 汇总回单条响应。
test('node client stream self loop', async () => {
  const srv = new Server();
  srv.registerBidiStream(SERVICE_KEY, 'sum', {
    newMsg: () => EchoReq.create(),
    handle: async (recv, sender) => {
      let count = 0;
      while (true) {
        const msg = await recvAsync(recv);
        if (msg === null) break;
        count++;
      }
      sender.send(EchoResp.create({ message: String(count), from: 'client-stream-sum' }));
      sender.close();
    },
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const bs = await c.invokeBidiStream(SERVICE_KEY, 'sum', [], () => EchoResp.create());
    for (let i = 0; i < 3; i++) {
      bs.send(EchoReq.create({ message: 'x' }));
    }
    bs.closeSend();
    const resp = await bs.recv();
    assert.strictEqual(resp.from, 'client-stream-sum');
    assert.strictEqual(resp.message, '3');
    const tail = await bs.recv();
    assert.strictEqual(tail, null); // EOF
    c.close();
  } finally {
    srv.stop();
  }
});

// server-streaming：server 推 3 条。
test('node server stream self loop', async () => {
  const srv = new Server();
  srv.registerStream(SERVICE_KEY, 'ss', async (paramTypes, paramBytes, sender) => {
    for (const m of ['s1', 's2', 's3']) {
      sender.send(EchoResp.create({ message: m, from: 'server-stream' }));
    }
    sender.close();
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  try {
    const addr = srv.actualAddr();
    const c = new Client([addr.host, addr.port]);
    const bs = await c.invokeBidiStream(SERVICE_KEY, 'ss',
      [EchoReq.create({ message: 'go' })], () => EchoResp.create());
    const got = [];
    while (true) {
      const r = await bs.recv();
      if (r === null) break;
      got.push(r.message);
    }
    assert.deepStrictEqual(got, ['s1', 's2', 's3']);
    c.close();
  } finally {
    srv.stop();
  }
});
