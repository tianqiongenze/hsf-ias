// 超图组合器——supergraph_check.py 的 node 侧半边（docs/28 G-17 ① 代码半边，ADR-HSF-047）。
//
// 只用 gw 自己的 @apollo/composition：与网关运行时同一份组合库、同一版本，组合结论才等价于
// 「网关启动那一刻 supergraph 能不能拼出来」。本文件不读仓库、不写文件，纯进出：
//   stdin  {"scenarios":[{"id":"…","sources":[{"name":"iam","url":"http://…","sdl":"…"}]}]}
//   stdout {"results":[{"id":"…","status":"OK|FAIL","errors":[…],"sdl_sha256":"…","sdl_bytes":N}]}
// 组合库未安装时输出 {"skipped": "…"}：交回调用方按 SKIP 口径处置，这里绝不假装通过。
'use strict';
const crypto = require('crypto');
const path = require('path');

const gwDir = path.resolve(__dirname, '..', 'gw');
let composition;
try {
  composition = require(require.resolve('@apollo/composition', { paths: [gwDir] }));
} catch (err) {
  process.stdout.write(JSON.stringify({
    skipped: 'composition library not installed',
    detail: String((err && err.message) || err),
  }));
  process.exit(0);
}

function readStdin() {
  return new Promise((resolve, reject) => {
    let data = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (chunk) => { data += chunk; });
    process.stdin.on('end', () => resolve(data));
    process.stdin.on('error', reject);
  });
}

function composeOne(scenario) {
  const sources = Array.isArray(scenario.sources) ? scenario.sources : [];
  if (!sources.length) {
    return { id: scenario.id, status: 'FAIL', errors: ['E_SUPERGRAPH_BLIND: 场景里一个子图都没有'] };
  }
  try {
    const services = sources.map((s) => ({ name: s.name, url: s.url, typeDefs: s.sdl }));
    const result = composition.composeServices(services);
    const errors = (result.errors || []).flatMap((e) => {
      const inner = Array.isArray(e.errors) ? e.errors.map((x) => String(x.message)) : [];
      return inner.length ? inner : [String(e.message)];
    });
    if (errors.length || !result.supergraphSdl) {
      return { id: scenario.id, status: 'FAIL',
        errors: errors.length ? errors : ['组合器没有产出 supergraph SDL'] };
    }
    return {
      id: scenario.id,
      status: 'OK',
      errors: [],
      sdl_sha256: crypto.createHash('sha256').update(result.supergraphSdl).digest('hex'),
      sdl_bytes: Buffer.byteLength(result.supergraphSdl, 'utf8'),
    };
  } catch (err) {
    // 组合库对非法 SDL 可能直接抛异常：异常也是「拼不出来」的一种判定，必须落回结果而不是让进程崩掉
    return { id: scenario.id, status: 'FAIL', errors: [String((err && err.message) || err)] };
  }
}

readStdin().then((raw) => {
  let payload;
  try {
    payload = JSON.parse(raw);
  } catch (err) {
    process.stdout.write(JSON.stringify({ fatal: 'stdin 不是合法 JSON: ' + String(err.message) }));
    process.exit(0);
  }
  const scenarios = (payload && Array.isArray(payload.scenarios)) ? payload.scenarios : [];
  process.stdout.write(JSON.stringify({ results: scenarios.map(composeOne) }));
}).catch((err) => {
  process.stdout.write(JSON.stringify({ fatal: String((err && err.message) || err) }));
});
