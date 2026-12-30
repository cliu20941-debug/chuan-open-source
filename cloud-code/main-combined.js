/**
 * ============================================================================
 * DRAFT ONLY — 未部署，未发过任何邮件，文件里没有任何密码 / 授权码
 * Draft only — NOT deployed, NO email has been sent, NO credential in this file
 * ============================================================================
 *
 * 用途：川的个人网站（https://cliu20941-debug.github.io/chuan-homepage/）
 *      访客注册邮箱验证码的 Back4app Cloud Code（cloud/main.js 全量替换草稿）
 *
 * 前端约定（index.html 内嵌 JS，已核实）：
 *   - 发码：POST /functions/sendRegisterCode   { email }
 *         成功后页面提示「验证码已由QQ邮箱发出，10分钟内有效」，
 *         前端启动 60 秒重发倒计时。
 *   - 验码：POST /functions/verifyRegisterCode { email, code }
 *         通过后前端再 POST /users { username: email, email, password } 建用户。
 *
 * 2026-12-30 核实的问题：
 *   Gmail 主用套 Back4app 的 cloud/main.js 只有 118 行，只有
 *   logVisit / adminPing / cleanupVisitors 三个函数，
 *   sendRegisterCode / verifyRegisterCode 完全不存在，
 *   也没有任何发邮件代码、发件人配置、环境变量。
 *   所以验证码功能是缺失的，不是前端配错了。
 *
 * 本草稿新增的两个函数：
 *   - sendRegisterCode    发 6 位验证码
 *   - verifyRegisterCode  校验 6 位验证码
 *
 * 规格（川已同意）：
 *   - 6 位数字验证码，数据库只存哈希，绝不存明文，日志里绝不打印验证码
 *   - 10 分钟过期
 *   - 同一邮箱 60 秒内只能发一次
 *   - 同一邮箱每天发送上限（默认 10 次）
 *   - 验错达到上限（默认 5 次）验证码作废
 *   - 校验成功后删除验证码记录
 *
 * 发邮件方式（本草稿的选择，请先看这里）：
 *   首选 nodemailer（如果 Back4app Cloud Code 环境里装了它）；
 *   如果 require('nodemailer') 失败，自动回退到只用 Node 内置模块
 *   （tls + crypto）手写的 SMTP 客户端，直连 smtp.qq.com:465（SSL）。
 *   所以本文件不依赖任何第三方包也能工作。
 *   如果 Back4app 不允许 Cloud Code 对外直连 smtp.qq.com:465，
 *   或者不允许 require 第三方包，两种方式都会失败——部署前必须先确认
 *   这一点（见文件末尾「部署前必须确认的开放问题」）。
 *
 * 必需的环境变量（在 Back4app 控制台 > App Settings > Environment
 * Variables 里设置，不要写进代码、不要发进聊天）：
 *   SMTP_HOST   发件服务器，默认 smtp.qq.com
 *   SMTP_PORT   端口，默认 465（SSL）
 *   SMTP_USER   发件邮箱，即 1847754559@qq.com（川已选定的发件邮箱）
 *   SMTP_PASS   QQ 邮箱授权码（不是 QQ 登录密码！是 QQ 邮箱设置里开
 *               SMTP 后生成的授权码，川已通过安全卡片提交，请在
 *               Back4app 环境变量里填入，不要写进代码）
 *   SMTP_FROM   可选，发件人显示地址，默认等于 SMTP_USER
 *   CODE_SALT   可选但强烈建议设置：一段随机字符串，用于给验证码哈希
 *               加盐。没有它也能跑，但哈希是确定性的，安全性会打折。
 *
 * 已有函数说明：
 *   logVisit / adminPing / cleanupVisitors 以及下面的 beforeSave、
 *   isBot / extractIp / extractVisitorFields / getGeoInfo，
 *   是按 2026-12-30 在 Back4app 编辑器里看到的 118 行 main.js 的
 *   概要原样保留的，不是逐字复制——部署前必须先和线上 main.js
 *   逐行比对（diff），以线上版本为准，不要直接覆盖丢掉原有逻辑。
 *   其中 cleanupVisitors 在原文件里是 Parse.Cloud.define（不是 job），
 *   本草稿保留了这一点；原文件删的是 180 天前的 Visitor 记录。
 *
 * 部署步骤（草稿阶段不执行）：
 *   1. 在 Back4app 控制台先把线上 cloud/main.js 原文备份下来。
 *   2. 设置上面列出的环境变量。
 *   3. 把本文件内容粘贴进 Cloud Code 编辑器，点 Deploy。
 *   4. 用一个真实邮箱在网站上点「发送验证码」，确认能收到、
 *      10 分钟内能注册成功，再对外说修好了。
 * ============================================================================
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
// 已有配置（保留）：管理员邮箱，只用于 logVisit 判断访问者是不是管理员
// ---------------------------------------------------------------------------
const ADMIN_EMAILS = ['cliu20941@gmail.com'];

// ---------------------------------------------------------------------------
// 已有辅助函数（保留，概要复现；部署前以线上 main.js 为准）
// ---------------------------------------------------------------------------
function isBot(userAgent) {
  if (!userAgent) return false;
  return /bot|crawl|spider|slurp|facebookexternalhit|twitterbot/i.test(userAgent);
}

function extractIp(request) {
  const headers = (request && request.headers) || {};
  const forwarded = headers['x-forwarded-for'] || headers['X-Forwarded-For'] || '';
  if (forwarded) return String(forwarded).split(',')[0].trim();
  return (request && request.ip) || '';
}

function extractVisitorFields(request) {
  const params = (request && request.params) || {};
  return {
    path: params.path || params.url || '/',
    userAgent: params.userAgent || (request.headers && request.headers['user-agent']) || '',
    referrer: params.referrer || '',
    ip: extractIp(request),
  };
}

async function getGeoInfo(ip) {
  if (!ip) return {};
  try {
    const res = await fetch('https://ipapi.co/' + encodeURIComponent(ip) + '/json/');
    if (!res.ok) return {};
    const data = await res.json();
    return {
      country: data.country_name || '',
      city: data.city || '',
      region: data.region || '',
    };
  } catch (e) {
    return {};
  }
}

// ---------------------------------------------------------------------------
// 已有 beforeSave（保留）：新注册用户 username 统一为小写邮箱
// 注意：管理员账号 chuan（username 为 chuan、email 为空）是走 Back4app
// 控制台直接建的，不走这条注册路径，所以不受这条规则影响。
// ---------------------------------------------------------------------------
Parse.Cloud.beforeSave(Parse.User, (request) => {
  const user = request.object;
  if (user.get('email')) {
    user.set('username', String(user.get('email')).toLowerCase());
    user.set('emailVerified', false);
    if (!user.get('role')) user.set('role', 'Member');
  }
});

// ---------------------------------------------------------------------------
// 已有函数 1：logVisit（保留，概要复现）
// ---------------------------------------------------------------------------
Parse.Cloud.define('logVisit', async (request) => {
  const fields = extractVisitorFields(request);
  const Visitor = Parse.Object.extend('Visitor');
  const visitor = new Visitor();
  // 原逻辑：用访问者邮箱（如果前端传了）判断是不是管理员；
  // 这里按原文件第 22 行 ADMIN_EMAILS 的用途保留：只做 isAdmin 标记，
  // 不做任何权限放行。
  const email = (request.params && request.params.email) || '';
  visitor.set('path', fields.path);
  visitor.set('userAgent', fields.userAgent);
  visitor.set('referrer', fields.referrer);
  visitor.set('ip', fields.ip);
  visitor.set('isBot', isBot(fields.userAgent));
  visitor.set('isAdmin', ADMIN_EMAILS.includes(String(email).toLowerCase()));
  const geo = await getGeoInfo(fields.ip);
  if (geo.country) visitor.set('country', geo.country);
  if (geo.city) visitor.set('city', geo.city);
  if (geo.region) visitor.set('region', geo.region);
  await visitor.save(null, { useMasterKey: true });
  return { success: true, id: visitor.id };
});

// ---------------------------------------------------------------------------
// 已有函数 2：adminPing（保留，概要复现）
// 注意：原文件里这个函数直接返回 ok，未做管理员身份校验；
// 本草稿未改这一点，部署前请确认这是否符合预期——如果要收紧，
// 应在这里校验 request.user 是否在 Admin 角色里。
// ---------------------------------------------------------------------------
Parse.Cloud.define('adminPing', async (request) => {
  return {
    ok: true,
    time: new Date().toISOString(),
    app: 'chuan-homepage',
    version: '1',
  };
});

// ---------------------------------------------------------------------------
// 已有函数 3：cleanupVisitors（保留，概要复现）
// 原文件里它是 Parse.Cloud.define（不是 Parse.Cloud.job），
// 删 180 天前的 Visitor 记录；定时任务每天 03:00 UTC 跑一次。
// 本草稿顺带清理已过期的 RegisterCode 记录，不影响原有行为。
// ---------------------------------------------------------------------------
Parse.Cloud.define('cleanupVisitors', async (request) => {
  const cutoff = new Date(Date.now() - 180 * 24 * 60 * 60 * 1000);
  const Visitor = Parse.Object.extend('Visitor');
  const query = new Parse.Query(Visitor);
  query.lessThan('createdAt', cutoff);
  query.limit(1000);
  const old = await query.find({ useMasterKey: true });
  for (const obj of old) {
    await obj.destroy({ useMasterKey: true });
  }

  // 顺带清理已过期 / 已作废的验证码记录。
  const RegisterCode = Parse.Object.extend('RegisterCode');
  const codeQuery = new Parse.Query(RegisterCode);
  codeQuery.lessThan('expiresAt', new Date());
  codeQuery.limit(1000);
  const expired = await codeQuery.find({ useMasterKey: true });
  for (const obj of expired) {
    await obj.destroy({ useMasterKey: true });
  }

  return { success: true, deleted: old.length, deletedCodes: expired.length };
});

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

/**
 * ============================================================================
 * 部署前必须确认的开放问题（不要凭空假设，部署前逐项核实）：
 * ============================================================================
 * 1. 线上 main.js 原文：本草稿里 logVisit / adminPing / cleanupVisitors /
 *    beforeSave / 辅助函数是按 2026-12-30 看到的概要复现的，不是逐字
 *    复制。部署前必须先把线上 118 行原文备份，再逐行比对，以线上为准。
 *    尤其注意：cleanupVisitors 原文件删的是 180 天前（本草稿沿用 180 天；
 *    早期另一份记录写的是 90 天，以线上为准）；adminPing 原文件未做
 *    管理员校验，本草稿也未改——要不要收紧请川确认。
 *    另外 logVisit 里原文件有一段 isAdmin 判断逻辑，本草稿按
 *    ADMIN_EMAILS 判断访问者邮箱的方式保留，比对时请按线上原文核对。
 * 2. nodemailer 是否可用：Back4app Cloud Code 环境是否预装 nodemailer
 *    未核实。本草稿已做回退（没有就用内置 tls 手写 SMTP），但回退
 *    的前提是 Cloud Code 允许对外直连 smtp.qq.com:465。
 *    请先确认：Back4app 免费套餐是否允许 Cloud Code 对外发起到
 *    smtp.qq.com:465 的 TLS 连接；如不允许，改用哪种发件方式
 *    （例如改用 HTTP 邮件 API）需要另外选型。
 * 3. QQ 邮箱授权码：SMTP_PASS 必须填 QQ 邮箱的授权码，不是 QQ 登录
 *    密码。授权码由川通过安全卡片提交，部署的人请在 Back4app 环境
 *    变量里填入，绝不要写进代码、不要发进聊天、不要提交到 GitHub。
 *    如果授权码换过，环境变量也要同步换，否则发信会报 535 认证失败。
 * 4. CODE_SALT：强烈建议在环境变量里设一段随机字符串；不设也能跑，
 *    但验证码哈希是确定性的。设了之后不要再改，改了旧的未过期码会
 *    全部失效（新发的码不受影响）。
 * 5. Parse 类权限：RegisterCode 类需要在 Back4app 数据浏览器里建好，
 *    并确认客户端不能直接读/写它（只能由 Cloud Code 用 masterKey
 *    操作）。部署后第一次发码前，先在数据浏览器确认 RegisterCode
 *    表已自动创建且字段为 email / codeHash / expiresAt / attempts / used。
 * 6. 部署后实测：部署完先用一个真实邮箱在网站上走完整流程——
 *    发码、收到邮件、10 分钟内注册成功；再测 60 秒内重发被拒、
 *    错码 5 次作废、过期码失效。川在手机上实测通过之前，不要对外
 *    说验证码修好了。
 * ============================================================================
 */
