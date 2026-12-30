// chuan-parse-proxy: forwards ONLY to Back4app Parse API for 川's website.
// No open proxy: target is hard-coded, never taken from the request.
// Does not log or store session tokens, passwords or verification codes.
const express = require('express');
const cors = require('cors');
const TARGET = 'https://parseapi.back4app.com';
const ALLOWED_ORIGIN = 'https://cliu20941-debug.github.io';
const app = express();
app.use(cors({ origin: ALLOWED_ORIGIN }));
app.use(express.raw({ type: '*/*', limit: '1mb' }));
app.get('/', (req, res) => res.json({ ok: true }));
app.use(async (req, res) => {
  try {
    const url = TARGET + req.path + (req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : '');
    const headers = {};
    for (const [k, v] of Object.entries(req.headers)) {
      const lk = k.toLowerCase();
      if (['host', 'connection', 'content-length'].includes(lk)) continue;
      headers[k] = v;
    }
    const r = await fetch(url, { method: req.method, headers, body: ['GET', 'HEAD'].includes(req.method) ? undefined : req.body });
    const buf = Buffer.from(await r.arrayBuffer());
    res.status(r.status);
    const ct = r.headers.get('content-type');
    if (ct) res.set('content-type', ct);
    res.send(buf);
  } catch (e) {
    res.status(502).json({ error: 'proxy_failed' });
  }
});
const port = process.env.PORT || 3000;
app.listen(port, '0.0.0.0', () => console.log('proxy listening on ' + port));
