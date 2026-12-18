const test = require('node:test');
const assert = require('node:assert/strict');
const net = require('node:net');
const { once } = require('node:events');
const { Client } = require('../client/client');
const { Frame, encode, decode, ShortReadError, FRAME_REQUEST, FRAME_RESPONSE,
  FRAME_HEARTBEAT_PING, FRAME_HEARTBEAT_PONG } = require('../frame/frame');

test('stale PONG expires the old connection and a new connection can serve calls', { timeout: 4000 }, async t => {
  let client;
  let connections = 0;
  let probes = 0;
  let first;
  let startCall;
  const ready = new Promise(resolve => { startCall = resolve; });
  const server = net.createServer(sock => {
    const connection = ++connections;
    let buf = Buffer.alloc(0);
    sock.on('data', chunk => {
      buf = Buffer.concat([buf, chunk]);
      while (buf.length) {
        let result;
        try { result = decode(buf); } catch (e) {
          if (e instanceof ShortReadError) return;
          throw e;
        }
        buf = buf.subarray(result.consumed);
        const { frameType, requestId } = result.frame;
        if (frameType === FRAME_HEARTBEAT_PING) {
          if (connection === 1) {
            probes++;
            if (probes === 1) first = requestId;
            if (probes === 2) {
              assert.notEqual(requestId, first);
              startCall();
            }
          }
          const id = connection === 1 ? first : requestId;
          sock.write(encode(new Frame({ frameType: FRAME_HEARTBEAT_PONG, requestId: id })));
        } else if (frameType === FRAME_REQUEST && connection > 1) {
          sock.write(encode(new Frame({ frameType: FRAME_RESPONSE, requestId })));
        }
      }
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => { client?.close(); server.close(); });
  client = new Client(['127.0.0.1', server.address().port], {
    autoReconnect: true, reconnectInitialMs: 20, heartbeatIntervalMs: 40, heartbeatTimeoutMs: 150
  });
  await ready;
  const nextConnection = once(server, 'connection');
  await assert.rejects(client.call('svc', 'slow', [], null), /connection closed/);
  await nextConnection;
  // Wait until the client has installed its replacement socket.
  while (client.isReconnecting()) await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(await client.call('svc', 'ok', [], null), null);
});
