/**
 * register.js — 川的个人网站注册验证码（Back4app Cloud Code 拆分文件）
 * Split-file workaround: upload this as a NEW file cloud/register.js in the
 * Back4app dashboard, then add ONE line to the live cloud/main.js:
 *   require('./register.js');
 * This file contains ONLY the registration-code code, extracted verbatim
 * from ~/workspace/chuan-homepage-cloud-code/main.js (578-line draft).
 * It does NOT duplicate logVisit / adminPing / cleanupVisitors /
 * beforeSave(Parse.User) / visitor helpers — those stay in main.js.
 *
 * Functions defined here:
 *   sendRegisterCode    POST /functions/sendRegisterCode   { email }
 *   verifyRegisterCode  POST /functions/verifyRegisterCode { email, code }
 * Spec: 6-digit code, hash only (HMAC-SHA-256, never plaintext, never
 * logged), 10 min expiry, 60s resend limit, 10/day default, 5 wrong
 * attempts invalidates, delete on success.
 * Mail: nodemailer first if installed, else hand-written SMTP via
 * Node built-in tls/crypto to smtp.qq.com:465 (SSL).
 * Env vars (set in Back4app dashboard, NOT in code, no credentials here):
 *   SMTP_HOST (default smtp.qq.com), SMTP_PORT (default 465),
 *   SMTP_USER (1847754559@qq.com), SMTP_PASS (QQ mailbox authorization
 *   code, NOT the QQ login password), SMTP_FROM (optional, default
 *   SMTP_USER), CODE_SALT (optional but recommended),
 *   REGISTER_CODE_DAILY_LIMIT (default 10), MAX_VERIFY_ATTEMPTS (default 5)
 *
 * UNPROVEN: require() of a sibling file in Back4app's managed Parse
 * Server is documented in principle but NOT verified for this app.
 * Test sendRegisterCode immediately after deploy; if it is not defined,
 * fall back to the b4a CLI deploy of the full 578-line main.js.
 */

const crypto = require('crypto');
const tls = require('tls');

// ---------------------------------------------------------------------------
// 发邮件：首选 nodemailer（如果装了），否则用内置 tls 手写 SMTP
// ---------------------------------------------------------------------------
let nodemailer = null;
try {
  // Back4app Cloud Code 默认不一定装 nodemailer；装了就用它，没装也不报错。
  nodemailer = require('nodemailer');
} catch (e) {
  nodemailer = null;
}

function getSmtpConfig() {
  const host = process.env.SMTP_HOST || 'smtp.qq.com';
  const port = parseInt(process.env.SMTP_PORT || '465', 10);
  const user = process.env.SMTP_USER || '';
  const pass = process.env.SMTP_PASS || '';
  const from = process.env.SMTP_FROM || user;
  if (!user || !pass) {
    throw new Parse.Error(
      Parse.Error.OTHER_CAUSE,
      '邮件服务未配置：请在 Back4app 环境变量里设置 SMTP_USER 和 SMTP_PASS（QQ 邮箱授权码）。'
    );
  }
  return { host, port, user, pass, from };
}

// --- 手写 SMTP 客户端（只用 Node 内置 tls，不依赖任何第三方包）----------
// 流程：465 端口 TLS 直连 -> EHLO -> AUTH LOGIN -> MAIL FROM -> RCPT TO
//      -> DATA -> 邮件头+正文 -> . -> QUIT。只认 2xx/3xx 的响应码。
function smtpSendRaw({ host, port, user, pass, from, to, subject, text }) {
  return new Promise((resolve, reject) => {
    const socket = tls.connect(port, host, { servername: host });
    const timer = setTimeout(() => {
      try { socket.destroy(); } catch (e) {}
      reject(new Error('SMTP 连接超时'));
    }, 20000);
    const finish = (err, result) => {
      clearTimeout(timer);
      try { socket.destroy(); } catch (e) {}
      if (err) reject(err);
      else resolve(result);
    };

    let buffer = '';
    let step = 0; // 0 等 220 问候，1 EHLO 后，2 AUTH 用户名后，3 AUTH 密码后，
                  // 4 MAIL FROM 后，5 RCPT TO 后，6 DATA 354 后，7 正文 . 后
    const b64 = (s) => Buffer.from(s, 'utf8').toString('base64');
    // 主题用 RFC 2047 编码，避免中文乱码。
    const encodedSubject = '=?UTF-8?B?' + Buffer.from(subject, 'utf8').toString('base64') + '?=';
    const dataLines = [
      'From: ' + from,
      'To: ' + to,
      'Subject: ' + encodedSubject,
      'Content-Type: text/plain; charset=UTF-8',
      'Content-Transfer-Encoding: 8bit',
      '',
      text,
    ];

    socket.setEncoding('utf8');
    socket.on('error', (err) => finish(err));
    socket.on('data', (chunk) => {
      buffer += chunk;
      // SMTP 响应以 "\r\n" 结尾，最后一行是 "数字+空格" 开头。
      if (!/\r\n$/.test(buffer)) return;
      const lines = buffer.split('\r\n').filter(Boolean);
      const last = lines[lines.length - 1] || '';
      const code = parseInt(last.slice(0, 3), 10);
      if (isNaN(code)) return;
      buffer = '';
      const send = (s) => socket.write(s + '\r\n');

      if (step === 0) {
        if (code !== 220) return finish(new Error('SMTP 问候失败：' + last));
        step = 1;
        send('EHLO chuan-homepage');
      } else if (step === 1) {
        if (code !== 250) return finish(new Error('SMTP EHLO 失败：' + last));
        step = 2;
        send('AUTH LOGIN');
      } else if (step === 2) {
        if (code !== 334) return finish(new Error('SMTP AUTH 失败：' + last));
        step = 3;
        send(b64(user));
      } else if (step === 3) {
        if (code !== 334) return finish(new Error('SMTP 用户名失败：' + last));
        step = 4;
        send(b64(pass));
      } else if (step === 4) {
        if (code !== 235) return finish(new Error('SMTP 密码/授权码失败：' + last));
        step = 5;
        send('MAIL FROM:<' + from + '>');
      } else if (step === 5) {
        if (code !== 250) return finish(new Error('SMTP 发件人失败：' + last));
        step = 6;
        send('RCPT TO:<' + to + '>');
      } else if (step === 6) {
        if (code !== 250) return finish(new Error('SMTP 收件人失败：' + last));
        step = 7;
        send('DATA');
      } else if (step === 7) {
        if (code !== 354) return finish(new Error('SMTP DATA 失败：' + last));
        step = 8;
        send(dataLines.join('\r\n') + '\r\n.');
      } else if (step === 8) {
        if (code !== 250) return finish(new Error('SMTP 发送失败：' + last));
        step = 9;
        send('QUIT');
      } else if (step === 9) {
        finish(null, { ok: true });
      }
    });
  });
}

async function sendMail({ to, subject, text }) {
  const cfg = getSmtpConfig();
  if (nodemailer) {
    const transporter = nodemailer.createTransport({
      host: cfg.host,
      port: cfg.port,
      secure: cfg.port === 465,
      auth: { user: cfg.user, pass: cfg.pass },
    });
    await transporter.sendMail({ from: cfg.from, to, subject, text });
    return;
  }
  await smtpSendRaw({ ...cfg, to, subject, text });
}

// ---------------------------------------------------------------------------
// 验证码：生成、哈希、校验
// ---------------------------------------------------------------------------
// 注意：绝不在任何地方记录验证码明文（包括 console.log / Parse 日志）。
const CODE_TTL_MS = 10 * 60 * 1000;      // 10 分钟有效
const RESEND_INTERVAL_MS = 60 * 1000;    // 同一邮箱 60 秒只能发一次
const DAILY_LIMIT = parseInt(process.env.REGISTER_CODE_DAILY_LIMIT || '10', 10);
const MAX_VERIFY_ATTEMPTS = parseInt(process.env.MAX_VERIFY_ATTEMPTS || '5', 10);

function normalizeEmail(raw) {
  if (typeof raw !== 'string') return '';
  return raw.trim().toLowerCase();
}

function isValidEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email) && email.length <= 254;
}

function hashCode(email, code) {
  const salt = process.env.CODE_SALT || '';
  return crypto
    .createHmac('sha256', salt || 'chuan-homepage-register-code')
    .update(email + ':' + code)
    .digest('hex');
}

function timingSafeEqualHex(a, b) {
  const bufA = Buffer.from(a, 'hex');
  const bufB = Buffer.from(b, 'hex');
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}


// ---------------------------------------------------------------------------
// 新增函数 1：sendRegisterCode — 发 6 位注册验证码
// POST /functions/sendRegisterCode  { email }
// 成功：{ success: true }（前端随即显示「验证码已由QQ邮箱发出」）
// 失败：抛错，前端会显示后端返回的错误信息；发码失败时不留有效验证码。
// ---------------------------------------------------------------------------
Parse.Cloud.define('sendRegisterCode', async (request) => {
  const email = normalizeEmail(request.params && request.params.email);
  if (!email || !isValidEmail(email)) {
    throw new Parse.Error(Parse.Error.VALIDATION_ERROR, '请填写正确的邮箱。');
  }

  // 该邮箱是否已经注册过？已注册就不用再发码，直接提示去登录。
  const userQuery = new Parse.Query(Parse.User);
  userQuery.equalTo('email', email);
  userQuery.limit(1);
  const existing = await userQuery.find({ useMasterKey: true });
  if (existing.length > 0) {
    throw new Parse.Error(
      Parse.Error.VALIDATION_ERROR,
      '该邮箱已注册，请直接登录。'
    );
  }

  const now = new Date();
  const RegisterCode = Parse.Object.extend('RegisterCode');

  // 60 秒内只能发一次：查该邮箱最近一条验证码记录。
  const recentQuery = new Parse.Query(RegisterCode);
  recentQuery.equalTo('email', email);
  recentQuery.descending('createdAt');
  recentQuery.limit(1);
  const recent = await recentQuery.find({ useMasterKey: true });
  if (recent.length > 0) {
    const lastCreated = recent[0].createdAt;
    if (lastCreated && now.getTime() - lastCreated.getTime() < RESEND_INTERVAL_MS) {
      throw new Parse.Error(
        Parse.Error.OTHER_CAUSE,
        '发送太频繁了，请 60 秒后再试。'
      );
    }
  }

  // 每天发送上限：查该邮箱过去 24 小时的发码次数。
  const dayAgo = new Date(now.getTime() - 24 * 60 * 60 * 1000);
  const dayQuery = new Parse.Query(RegisterCode);
  dayQuery.equalTo('email', email);
  dayQuery.greaterThan('createdAt', dayAgo);
  const dayCount = await dayQuery.count({ useMasterKey: true });
  if (dayCount >= DAILY_LIMIT) {
    throw new Parse.Error(
      Parse.Error.OTHER_CAUSE,
      '今天发送次数已达上限，请明天再试。'
    );
  }

  // 生成 6 位验证码（只在内存里出现一次，绝不写日志、绝不存明文）。
  const code = String(crypto.randomInt(100000, 1000000));

  // 先把该邮箱之前未使用的验证码作废，避免同一时间有多个有效码。
  const oldQuery = new Parse.Query(RegisterCode);
  oldQuery.equalTo('email', email);
  oldQuery.equalTo('used', false);
  oldQuery.limit(1000);
  const oldCodes = await oldQuery.find({ useMasterKey: true });
  for (const obj of oldCodes) {
    await obj.destroy({ useMasterKey: true });
  }

  const record = new RegisterCode();
  record.set('email', email);
  record.set('codeHash', hashCode(email, code));
  record.set('expiresAt', new Date(now.getTime() + CODE_TTL_MS));
  record.set('attempts', 0);
  record.set('used', false);
  await record.save(null, { useMasterKey: true });

  // 发邮件。失败时删掉刚存的验证码，前端不会误以为「已发出」。
  try {
    await sendMail({
      to: email,
      subject: '川的个人网站注册验证码',
      text:
        '你好，这里是川的个人网站。\n\n' +
        '你的注册验证码是：' + code + '\n\n' +
        '验证码 10 分钟内有效，请尽快填写。不要把验证码告诉别人。\n' +
        '如果你没有注册，请忽略这封邮件。\n',
    });
  } catch (e) {
    try {
      await record.destroy({ useMasterKey: true });
    } catch (destroyErr) {}
    // 日志里只记「发给谁失败、为什么」，绝不记验证码。
    console.error('sendRegisterCode mail failed for ' + email + ': ' + (e && e.message ? e.message : e));
    throw new Parse.Error(
      Parse.Error.OTHER_CAUSE,
      '验证码发送失败，请稍后再试。'
    );
  }

  return { success: true };
});

// ---------------------------------------------------------------------------
// 新增函数 2：verifyRegisterCode — 校验 6 位注册验证码
// POST /functions/verifyRegisterCode  { email, code }
// 成功：{ success: true, verified: true }，并删除验证码记录；
//       前端随后 POST /users 建用户。
// 失败：抛错。验错达到上限时验证码作废。
// ---------------------------------------------------------------------------
Parse.Cloud.define('verifyRegisterCode', async (request) => {
  const email = normalizeEmail(request.params && request.params.email);
  const code = String((request.params && request.params.code) || '').trim();
  if (!email || !isValidEmail(email)) {
    throw new Parse.Error(Parse.Error.VALIDATION_ERROR, '请填写正确的邮箱。');
  }
  if (!/^\d{6}$/.test(code)) {
    throw new Parse.Error(Parse.Error.VALIDATION_ERROR, '请输入 6 位验证码。');
  }

  const now = new Date();
  const RegisterCode = Parse.Object.extend('RegisterCode');
  const query = new Parse.Query(RegisterCode);
  query.equalTo('email', email);
  query.equalTo('used', false);
  query.greaterThan('expiresAt', now);
  query.descending('createdAt');
  query.limit(1);
  const found = await query.find({ useMasterKey: true });

  if (found.length === 0) {
    throw new Parse.Error(
      Parse.Error.VALIDATION_ERROR,
      '验证码不存在或已过期，请重新发送。'
    );
  }

  const record = found[0];
  const attempts = record.get('attempts') || 0;

  if (attempts >= MAX_VERIFY_ATTEMPTS) {
    try {
      await record.destroy({ useMasterKey: true });
    } catch (e) {}
    throw new Parse.Error(
      Parse.Error.VALIDATION_ERROR,
      '验证次数过多，验证码已作废，请重新发送。'
    );
  }

  const expectedHash = record.get('codeHash') || '';
  const ok = expectedHash && timingSafeEqualHex(hashCode(email, code), expectedHash);

  if (!ok) {
    const nextAttempts = attempts + 1;
    record.set('attempts', nextAttempts);
    if (nextAttempts >= MAX_VERIFY_ATTEMPTS) {
      // 达到上限就作废，不再留着。
      await record.destroy({ useMasterKey: true });
      throw new Parse.Error(
        Parse.Error.VALIDATION_ERROR,
        '验证码错误，验证次数过多，验证码已作废，请重新发送。'
      );
    }
    await record.save(null, { useMasterKey: true });
    throw new Parse.Error(Parse.Error.VALIDATION_ERROR, '验证码错误，请重新输入。');
  }

  // 校验成功：按约定删除验证码记录（只能用一次）。
  await record.destroy({ useMasterKey: true });
  return { success: true, verified: true };
});

