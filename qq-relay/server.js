// QQ 30s watch relay: NapCat HTTP client -> here -> hook polls /status
// Stores NO message body, NO QQ numbers in responses. Only a counter.
// Env (server-side only): RELAY_SECRET (same as NapCat HTTP client token),
// CHUAN_QQ (sender to watch), SELF_QQ (bot account, ignore self), PORT.
const http = require('http');
const crypto = require('crypto');
const fs = require('fs');

const SECRET = process.env.RELAY_SECRET || '';
const CHUAN = String(process.env.CHUAN_QQ || '');
const SELF = String(process.env.SELF_QQ || '');
const PORT = process.env.PORT || 8080;
const STATE_FILE = process.env.STATE_FILE || '/tmp/qq-relay-state.json';

let seq = 0, updatedAt = 0;
try { const s = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')); seq = s.seq|0; updatedAt = s.updatedAt|0; } catch {}
function persist(){ try{ fs.writeFileSync(STATE_FILE, JSON.stringify({seq, updatedAt})); }catch{} }

function validSig(raw, header){
  if (!SECRET || !header) return false;
  const expect = 'sha1=' + crypto.createHmac('sha1', SECRET).update(raw).digest('hex');
  const a = Buffer.from(expect), b = Buffer.from(String(header));
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

http.createServer((req, res) => {
  const send = (code, obj) => { res.writeHead(code, {'content-type':'application/json','cache-control':'no-store'}); res.end(JSON.stringify(obj)); };
  if (req.method === 'GET' && req.url === '/status') return send(200, {seq, updatedAt});
  if (req.method === 'GET' && req.url === '/health') return send(200, {ok:true});
  if (req.method !== 'POST' || req.url !== '/napcat/event') return send(404, {error:'not found'});
  let chunks = [], size = 0;
  req.on('data', c => { size += c.length; if (size > 262144) req.destroy(); else chunks.push(c); });
  req.on('end', () => {
    const raw = Buffer.concat(chunks);
    if (!validSig(raw, req.headers['x-signature'])) return send(401, {error:'bad signature'});
    let ev; try { ev = JSON.parse(raw.toString('utf8')); } catch { return send(400, {error:'bad json'}); }
    // Only Chuan's private messages to the bot. Body is never stored/logged.
    if (ev.post_type === 'message' && ev.message_type === 'private'
        && String(ev.user_id) === CHUAN && String(ev.user_id) !== SELF
        && (!SELF || String(ev.self_id) === SELF)) {
      seq += 1; updatedAt = Math.floor(Date.now()/1000); persist();
    }
    send(200, {ok:true});
  });
}).listen(PORT, () => console.log('qq-relay listening', PORT));
