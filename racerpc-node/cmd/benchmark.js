'use strict';

// Node 侧进程内 unary 压测工具，输出与 Go/Python benchmark 同格式单行 JSON。
//
// 用法：
//   node benchmark.js --duration=5 --concurrency=32
//   node benchmark.js --requests=100000 --concurrency=32

const path = require('node:path');
const protobuf = require('protobufjs');

const { Server } = require('../server/server.js');
const { Client } = require('../client/client.js');

const SERVICE_KEY = 'default/demo.EchoService:1.0.0';
const root = protobuf.loadSync(path.join(__dirname, '..', 'demo', 'echo.proto'));
const EchoReq = root.lookupType('demo.EchoReq');
const EchoResp = root.lookupType('demo.EchoResp');

function percentile(sorted, p) {
  if (!sorted.length) return 0;
  let idx = Math.floor((sorted.length * p) / 100);
  if (idx >= sorted.length) idx = sorted.length - 1;
  return sorted[idx];
}

async function main() {
  const args = parseArgs();
  const srv = new Server();
  srv.register(SERVICE_KEY, 'echo', async (paramTypes, paramBytes) => {
    const req = EchoReq.decode(paramBytes[0]);
    return EchoResp.create({ message: req.message, from: 'node-server' });
  });
  await srv.start({ host: '127.0.0.1', port: 0 });
  const addr = srv.actualAddr();
  const c = new Client([addr.host, addr.port]);

  try {
    // 预热
    for (let i = 0; i < 200; i++) {
      await c.call(SERVICE_KEY, 'echo', [EchoReq.create({ message: args.message })], EchoResp);
    }

    const latencies = [];
    let total = 0;
    let errs = 0;
    let stop = false;

    async function worker() {
      while (true) {
        if (args.requests > 0) {
          if (total >= args.requests) return;
        } else if (stop) return;
        const start = process.hrtime.bigint();
        try {
          await c.call(SERVICE_KEY, 'echo',
            [EchoReq.create({ message: args.message })], EchoResp);
        } catch (_) {
          errs++;
        }
        const dUs = Number(process.hrtime.bigint() - start) / 1000; // us
        total++;
        latencies.push(dUs);
      }
    }

    const t0 = Date.now();
    const workers = Array.from({ length: args.concurrency }, () => worker());
    if (args.requests > 0) {
      await Promise.all(workers);
    } else {
      setTimeout(() => { stop = true; }, args.duration * 1000);
      await Promise.all(workers);
    }
    const elapsed = (Date.now() - t0) / 1000;

    latencies.sort((a, b) => a - b);
    const qps = elapsed > 0 ? total / elapsed : 0;
    const out = {
      lang: 'node', concurrency: args.concurrency,
      requests: total, duration_s: Math.round(elapsed * 100) / 100,
      qps: Math.round(qps), p50_us: Math.round(percentile(latencies, 50)),
      p99_us: Math.round(percentile(latencies, 99)), err: errs,
    };
    console.log(JSON.stringify(out));
  } finally {
    c.close();
    srv.stop();
  }
}

function parseArgs() {
  const a = { duration: 5, requests: 0, concurrency: 32, message: 'hi' };
  for (const arg of process.argv.slice(2)) {
    const m = /^--([^=]+)=(.*)$/.exec(arg);
    if (!m) continue;
    const [, k, v] = m;
    if (k === 'duration') a.duration = parseFloat(v);
    else if (k === 'requests') a.requests = parseInt(v, 10);
    else if (k === 'concurrency') a.concurrency = parseInt(v, 10);
    else if (k === 'message') a.message = v;
  }
  return a;
}

main().catch((e) => { console.error(e); process.exit(1); });
