#!/usr/bin/env python3
"""抖音私信 + 评论巡查脚本（走抖音网页官方入口）。

账号：只登 config.json 里 account.douyin_id 指定的那一个号（自己的主号），
不要登别的号。config 里 blocked_accounts 列出绝不登录的号，脚本启动时先检查，
命中的直接拒绝运行。不要把真实账号、密码、验证码、cookie、token 写进代码。
登录态存在本地 state/browser-profile（Playwright 持久化 profile），首次登录
必须本人扫码或短信验证（--mode login），登录态只存本机，不同步、不进记忆包。

浏览器用 Firefox，不用 Chromium：这台 VM 的出口代理会做 TLS 中间人拦截，
Chromium 连 CONNECT 隧道都建不起来（ERR_TUNNEL_CONNECTION_FAILED），而 Firefox
加 ignore_https_errors 后能正常打开抖音网页。ignore_https_errors 只影响
浏览器对证书的校验，不影响登录态本身；不要因此把账号密码写进代码。

架构（和 QQ 巡查一样）：hook 轮询 + worker 回复，不用 cron。
分工（川 2027-01-02 定）：这个脚本只做监测——poll 私信（含别人分享来
的视频卡片）、poll 评论（含自己视频下的新评论、回复和 @ 我的评论），
发现新的就写进 state/inbox.jsonl 和 seen.json，返回 wake；它不自动发
任何东西。真正的回复/评论/分享由 wake 起来的 worker（小小瑶）在抖音
网页版里做：worker 被叫醒后打开网页版，在网页里回私信、回评论、分享
视频。脚本里的发送模式（reply-dm / reply-comment / comment / share /
like / watch）是 worker 的手，只接受 worker 显式带 --worker 发起，
巡查/hook 永远不会调它们。
本脚本是一次性命令，每次跑完就退出；回复/评论/分享的内容由 worker 定。

刷视频（川 2027-01-02 定）：douyin-watch hook 一小时自动刷一轮
（browse.round_interval_min 60 分钟，一小时一次）；需要刷的时候 worker
也可以直接在网页版里现刷现看（--mode watch --worker）。

用法（都用 venv 里的 python）：
  .venv/bin/python douyin_dm.py --mode poll            只读：查新私信 + 新评论（监测，hook 调这个）
  .venv/bin/python douyin_dm.py --mode reply-dm --worker --to <对方昵称> --text <内容>
  .venv/bin/python douyin_dm.py --mode reply-comment --worker --video <视频URL或ID> --comment-key <评论key> --text <内容>
  .venv/bin/python douyin_dm.py --mode comment --worker --video <视频URL或ID> --text <内容>
  .venv/bin/python douyin_dm.py --mode share --worker --video <视频URL或ID> --target <好友昵称|repost> [--text <附带文字>]
  .venv/bin/python douyin_dm.py --mode like --worker --video <视频URL或ID>
  .venv/bin/python douyin_dm.py --mode watch --worker [--feed recommend|following] [--count N]
  .venv/bin/python douyin_dm.py --mode login           扫码登录（截图二维码等川扫）
  .venv/bin/python douyin_dm.py --mode selftest        不联网自测
  .venv/bin/python douyin_dm.py --mode dump-dom --url <页面URL>   保存页面 DOM 调选择器用

poll 输出：stdout 最后一行是结果 JSON：
  {"new": true/false, "reason": "...", "messages": [...], "comments": [...]}
  messages 每条：{"kind": "dm" | "video_share", "from_nickname": ..., "text": ...,
    "video_url": ...（只有 video_share 有）, "time_str": ..., "msg_id": ...}
  comments 每条：{"kind": "comment", "video": ..., "author": ..., "text": ...,
    "time_str": ..., "msg_id": ..., "mention": true/false（评论里有没有 @ 我）}
  msg_id 是派生 key：sha256(对方+视频+文本+时间)[:16] 前缀 dm:/cm:，DOM 不直接给稳定 id，
  所以“新”以该 key 不在 seen.json 里为准。

安全与限速：
- 只走抖音网页官方入口（私信页、评论框、分享按钮），不调不明接口，不直连 imapi 发消息。
- 回复（私信回复、评论回复）只回白名单 reply_allowlist 里的人，白名单默认空，
  川没定之前谁都不回；新评论、分享由 worker 按川的指示发起，不走白名单，但同样限速。
- 署名（川 2027-01-02 定的铁律）：凡是小小瑶代川发出去的文字，末尾都要加上
  “——由小小瑶代为回复”。脚本在发送前自动补（已有的不重复加），worker 写回复内容时
  不用自己加署名。适用：私信回复、评论回复、写评论、分享视频时的附带文字。
- 限速（每小时）：私信 30 条，评论 10 条，分享 10 条；超了就拒绝，不硬发。
- 密码、验证码、cookie、token 绝不写进代码、日志、汇报或任何文件。
"""
import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
CFG_PATH = BASE / "config.json"


def load_cfg() -> dict:
    return json.loads(CFG_PATH.read_text(encoding="utf-8"))


def save_cfg(cfg: dict) -> None:
    CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    try:
        with open(BASE / "douyin_dm.log", "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- seen / 去重
def load_seen(cfg: dict) -> set:
    p = BASE / cfg["seen_file"]
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()


def save_seen(cfg: dict, seen: set) -> None:
    (BASE / cfg["seen_file"]).write_text(
        json.dumps(sorted(seen)[-2000:], ensure_ascii=False), encoding="utf-8")


def msg_key(kind: str, who: str, video: str, text: str, ts_hint: str = "") -> str:
    raw = f"{kind}|{who}|{video}|{text}|{ts_hint}"
    return f"{kind}:" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def append_jsonl(rel: str, obj: dict) -> None:
    with open(BASE / rel, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 署名
SIGNATURE = "——由小小瑶代为回复"


def with_signature(text: str) -> str:
    """代本人发出去的文字末尾补署名（已有的不重复加；空文本不补）。"""
    t = (text or "").rstrip()
    if not t:
        return ""
    if t.endswith(SIGNATURE):
        return t
    return t + "\n" + SIGNATURE


# ---------------------------------------------------------------- 限速
def sent_in_last_hour(cfg: dict, kind: str) -> int:
    p = BASE / cfg["sent_file"]
    if not p.exists():
        return 0
    cutoff = time.time() - 3600
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        if row.get("kind") == kind and row.get("ts", 0) >= cutoff and row.get("ok"):
            n += 1
    return n


def check_rate_limit(cfg: dict, kind: str) -> tuple[bool, str]:
    limits = cfg.get("limits", {})
    cap = {"dm": limits.get("dm_per_hour", 30),
           "comment": limits.get("comment_per_hour", 10),
           "share": limits.get("share_per_hour", 10),
           "like": limits.get("like_per_hour", 30)}.get(kind, 10)
    used = sent_in_last_hour(cfg, kind)
    if used >= cap:
        return False, f"rate_limited: {kind} {used}/{cap} per hour"
    return True, f"{used}/{cap}"


def record_sent(cfg: dict, kind: str, text: str, ok: bool, extra: dict | None = None) -> None:
    row = {"kind": kind, "text": text, "ok": ok, "ts": int(time.time())}
    if extra:
        row.update(extra)
    append_jsonl(cfg["sent_file"], row)


# ---------------------------------------------------------------- Playwright
def proxy_config() -> dict | None:
    """从环境变量取出口代理配置（只在内存里用，不写进任何文件、不打印）。
    这台 VM 没有直连外网，必须走带认证的出口代理；Chromium 自己读不懂
    环境变量里的代理（含认证信息），所以这里解析出来交给 Playwright。"""
    from urllib.parse import urlparse
    raw = (os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
           or os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY") or "")
    if not raw:
        return None
    try:
        u = urlparse(raw)
        if not u.hostname or not u.port:
            return None
        cfg = {"server": f"{u.scheme or 'http'}://{u.hostname}:{u.port}"}
        if u.username:
            cfg["username"] = u.username
        if u.password:
            cfg["password"] = u.password
        return cfg
    except Exception:
        return None


# ---------------------------------------------------------------- 浏览器锁
# 私信巡查（45 秒一轮）和刷视频（30 分钟一轮）共用同一个 Firefox profile，
# 两个进程同时抢同一个 profile 会打架。用 flock 串行化：拿不到锁的等一会儿，
# 等不到就报 browser_busy（poll 当作 silent，下次再查），不硬抢。
import fcntl

_LOCK_FD = None


def acquire_browser_lock(timeout_sec: float) -> bool:
    global _LOCK_FD
    (BASE / "state").mkdir(exist_ok=True)
    fd = os.open(str(BASE / "state" / ".browser-lock"), os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.time() + timeout_sec
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _LOCK_FD = fd
            return True
        except BlockingIOError:
            if time.time() >= deadline:
                os.close(fd)
                return False
            time.sleep(0.5)


def release_browser_lock() -> None:
    global _LOCK_FD
    if _LOCK_FD is not None:
        try:
            fcntl.flock(_LOCK_FD, fcntl.LOCK_UN)
            os.close(_LOCK_FD)
        except Exception:
            pass
        _LOCK_FD = None


class BrowserBusy(Exception):
    pass


def launch_context(cfg: dict, lock_timeout: float = 10):
    """打开带持久化登录态的浏览器上下文。调用方负责 close_context。
    拿不到浏览器锁时抛 BrowserBusy。"""
    from playwright.sync_api import sync_playwright
    if not acquire_browser_lock(lock_timeout):
        raise BrowserBusy(f"browser busy after {lock_timeout}s")
    try:
        pw = sync_playwright().start()
        (BASE / "state").mkdir(exist_ok=True)
        launch_kw: dict = {}
        proxy = proxy_config()
        if proxy:
            launch_kw["proxy"] = proxy
        ctx = pw.firefox.launch_persistent_context(
            str(BASE / cfg["profile_dir"]),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
                  "--disable-extensions", "--renderer-process-limit=1",
                  "--disable-background-timer-throttling",
                  "--js-flags=--max-old-space-size=256", "--mute-audio"],
            viewport={"width": 1100, "height": 750},
            locale="zh-CN",
            ignore_https_errors=True,
            **launch_kw,
        )
        return pw, ctx
    except Exception:
        release_browser_lock()
        raise


def close_context(pw, ctx) -> None:
    try:
        ctx.close()
    except Exception:
        pass
    try:
        pw.stop()
    except Exception:
        pass
    release_browser_lock()


def is_logged_in(page) -> bool:
    """是否已登录：只要出现任一登录标记（扫码登录/验证码登录/密码登录/
    “登录后免费畅享”）就判定为未登录。只靠“没看到扫码登录”不够，
    因为登录弹窗可能晚几秒才出来。"""
    try:
        if "login" in page.url:
            return False
        for marker in ["扫码登录", "验证码登录", "密码登录", "登录后免费畅享"]:
            if page.locator(f"text={marker}").count():
                return False
        return True
    except Exception:
        return False


def open_chat_page(page) -> bool:
    page.goto("https://www.douyin.com/chat", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(6000)
    if is_logged_in(page):
        return True
    # 登录弹窗可能晚出，再等 4 秒复查一次
    page.wait_for_timeout(4000)
    return is_logged_in(page)


# ---------------------------------------------------------------- 私信：发现
def list_conversations(page) -> list[dict]:
    """读私信页左侧会话列表：昵称、最后一条预览、有没有未读标记。"""
    try:
        items = page.evaluate(
            """() => {
              const out = [];
              const els = document.querySelectorAll(
                '[class*="conversation"], [class*="chat-list"], [class*="session"]');
              const seen = new Set();
              els.forEach(el => {
                const t = (el.innerText || '').trim();
                if (!t || t.length > 200) return;
                const lines = t.split('\\n').map(s => s.trim()).filter(Boolean);
                if (!lines.length) return;
                const nick = lines[0];
                if (seen.has(nick)) return;
                seen.add(nick);
                const unread = !!el.querySelector(
                  '[class*="unread"], [class*="badge"], [class*="dot"]');
                out.push({nickname: nick, preview: lines.slice(1).join(' ').slice(0, 120),
                          unread: unread});
              });
              return out.slice(0, 10);
            }"""
        )
        return items or []
    except Exception as e:
        log(f"list_conversations failed: {e}")
        return []


def scrape_dm_bubbles(page) -> list[dict]:
    """抓当前打开的会话里的气泡。尽量只取对方发来的（左侧气泡）；
    位置判断不到时全取，之后用 sent 记录排除自己发过的。"""
    try:
        bubbles = page.evaluate(
            """() => {
              const out = [];
              const els = document.querySelectorAll(
                '[class*="message"], [class*="bubble"], [class*="chat-item"]');
              els.forEach(el => {
                const t = (el.innerText || '').trim();
                // 别人分享来的视频是视频卡片：卡片里带 /video/ 链接（缩略图+标题），
                // 没文字也算一条，不能只看文字气泡。
                let videoUrl = '';
                try {
                  const a = el.querySelector('a[href*="/video/"]');
                  if (a) {
                    const href = a.getAttribute('href') || '';
                    const m = href.match(/\\/video\\/(\\d+)/);
                    if (m) videoUrl = 'https://www.douyin.com/video/' + m[1];
                  }
                } catch (e) {}
                if ((!t || t.length > 500) && !videoUrl) return;
                let side = 'unknown';
                try {
                  const r = el.getBoundingClientRect();
                  const c = el.parentElement ? el.parentElement.getBoundingClientRect() : null;
                  if (r && c && c.width > 0) {
                    const mid = c.left + c.width / 2;
                    side = (r.left + r.width / 2) < mid ? 'incoming' : 'outgoing';
                  }
                } catch (e) {}
                const cls = (el.className || '').toString();
                if (/left|other|receiver|incoming/.test(cls)) side = 'incoming';
                if (/right|self|sender|outgoing|mine/.test(cls)) side = 'outgoing';
                out.push({text: t, side: side, video_url: videoUrl});
              });
              return out;
            }"""
        )
        return bubbles or []
    except Exception as e:
        log(f"scrape_dm_bubbles failed: {e}")
        return []


def poll_dms(cfg: dict, page, seen: set) -> tuple[list[dict], str]:
    """一轮私信检查。返回 (新消息列表, 原因)。"""
    if not open_chat_page(page):
        return [], "not_logged_in"
    convs = list_conversations(page)
    if not convs:
        return [], "no_conversations"
    own_sent = set()
    p = BASE / cfg["sent_file"]
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                if row.get("kind") == "dm" and row.get("ok"):
                    own_sent.add(row.get("text", ""))
            except Exception:
                continue
    new_msgs: list[dict] = []
    # 先只看有未读标记的会话；都没有未读时只看第一个会话的最新气泡。
    targets = [c for c in convs if c.get("unread")] or convs[:1]
    for conv in targets[:3]:
        nick = conv["nickname"]
        try:
            item = page.locator(f"text={nick}").first
            if item.count() == 0:
                continue
            item.click()
            page.wait_for_timeout(2500)
        except Exception as e:
            log(f"open conversation {nick} failed: {e}")
            continue
        for b in scrape_dm_bubbles(page):
            if b["side"] == "outgoing":
                continue
            video_url = b.get("video_url", "") or ""
            is_video = bool(video_url)
            text = (b.get("text") or "").strip()
            if is_video and not text:
                text = "[视频]"
            if not is_video and text in own_sent:
                continue
            kind = "video_share" if is_video else "dm"
            key = msg_key(kind, nick, video_url, text)
            if key in seen:
                continue
            seen.add(key)
            new_msgs.append({"kind": kind, "from_nickname": nick,
                             "text": text, "video_url": video_url,
                             "time_str": "", "msg_id": key})
    return new_msgs, ("new_dm" if new_msgs else "no_new_dm")


# ---------------------------------------------------------------- 私信：发送
def send_dm(cfg: dict, page, to_nickname: str, text: str) -> tuple[bool, str]:
    """在官方聊天输入框发私信。只回白名单里的人。发送前自动补署名。"""
    allow = cfg.get("reply_allowlist", [])
    if to_nickname not in allow:
        return False, f"not_in_allowlist: {to_nickname} 不在回复白名单里，先让川定"
    ok, info = check_rate_limit(cfg, "dm")
    if not ok:
        return False, info
    text = with_signature(text)
    if not open_chat_page(page):
        return False, "not_logged_in"
    try:
        item = page.locator(f"text={to_nickname}").first
        if item.count() == 0:
            return False, f"no_conversation: 找不到和 {to_nickname} 的会话"
        item.click()
        page.wait_for_timeout(2500)
        box = page.locator('[contenteditable="true"]').last
        if box.count() == 0:
            return False, "no_input_box: 找不到聊天输入框"
        box.click()
        page.keyboard.type(text, delay=random.randint(30, 90))
        page.wait_for_timeout(random.randint(600, 1500))
        page.keyboard.press("Enter")
        page.wait_for_timeout(1500)
        sent_ok = text[:20] in page.inner_text("body")
        record_sent(cfg, "dm", text, sent_ok, {"to": to_nickname})
        return sent_ok, ("sent" if sent_ok else "send_not_confirmed")
    except Exception as e:
        record_sent(cfg, "dm", text, False, {"to": to_nickname, "error": str(e)[:200]})
        return False, f"send_error: {e}"


# ---------------------------------------------------------------- 评论：发现
def discover_profile(cfg: dict, page) -> str:
    """登录后找自己的主页地址，存进 config。找不到就返回空。"""
    try:
        page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        # 点右上角头像进主页
        for sel in ['[class*="avatar"]', 'header [class*="user"]', 'text=我']:
            try:
                el = page.locator(sel).first
                if el.count():
                    el.click(timeout=3000)
                    page.wait_for_timeout(3000)
                    break
            except Exception:
                continue
        if "/user/" in page.url:
            cfg["profile_url"] = page.url.split("?")[0]
            save_cfg(cfg)
            return cfg["profile_url"]
    except Exception as e:
        log(f"discover_profile failed: {e}")
    return cfg.get("profile_url", "")


def list_video_urls(cfg: dict, page, n: int = 5) -> list[str]:
    """从主页取最近 n 条视频链接。"""
    profile_url = cfg.get("profile_url", "")
    if not profile_url:
        return []
    try:
        page.goto(profile_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        urls = page.evaluate(
            """() => {
              const out = [];
              document.querySelectorAll('a[href*="/video/"]').forEach(a => {
                const href = a.getAttribute('href') || '';
                const m = href.match(/\\/video\\/(\\d+)/);
                if (m && !out.includes(m[0])) out.push('https://www.douyin.com' + m[0]);
              });
              return out;
            }"""
        )
        return (urls or [])[:n]
    except Exception as e:
        log(f"list_video_urls failed: {e}")
        return []


def scrape_comments(page, video_url: str) -> list[dict]:
    """抓一个视频页的评论：作者、文本、时间。选择器是暂定的，
    登录后第一次要在真机页面核对（--mode dump-dom）。"""
    try:
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        items = page.evaluate(
            """() => {
              const out = [];
              const els = document.querySelectorAll(
                '[class*="comment-item"], [class*="commentItem"], [class*="reply-item"]');
              els.forEach(el => {
                const t = (el.innerText || '').trim();
                if (!t) return;
                const lines = t.split('\\n').map(s => s.trim()).filter(Boolean);
                if (lines.length < 2) return;
                out.push({author: lines[0], text: lines.slice(1).join(' ').slice(0, 300),
                          time_str: lines[lines.length - 1]});
              });
              return out.slice(0, 30);
            }"""
        )
        return items or []
    except Exception as e:
        log(f"scrape_comments {video_url} failed: {e}")
        return []


def is_mention_of_me(cfg: dict, text: str) -> bool:
    """这条评论有没有 @ 我（@昵称 或 @抖音号）。只看自己视频下的评论；
    别人视频下 @ 我的（要查通知中心）目前不覆盖，poll 里不报。"""
    if "@" not in (text or ""):
        return False
    acct = cfg.get("account", {})
    for name in (acct.get("nickname", ""), acct.get("douyin_id", "")):
        if name and f"@{name}" in text:
            return True
    return False


def poll_comments(cfg: dict, page, seen: set) -> tuple[list[dict], str]:
    """一轮评论检查（最近 5 条视频）。返回 (新评论列表, 原因)。
    抓到的包括顶层评论和别人回复的评论（reply-item 选择器）；@ 我的评论
    会打上 mention: true，方便 worker 一眼看到。"""
    profile_url = cfg.get("profile_url", "")
    if not profile_url:
        return [], "profile_not_configured"
    videos = list_video_urls(cfg, page, cfg.get("max_videos_check", 5))
    if not videos:
        return [], "no_videos"
    new_comments: list[dict] = []
    for video_url in videos:
        vid = video_url.rstrip("/").split("/")[-1]
        for c in scrape_comments(page, video_url):
            key = msg_key("cm", c["author"], vid, c["text"], c.get("time_str", ""))
            if key in seen:
                continue
            seen.add(key)
            new_comments.append({"kind": "comment", "video": video_url,
                                 "author": c["author"], "text": c["text"],
                                 "time_str": c.get("time_str", ""), "msg_id": key,
                                 "mention": is_mention_of_me(cfg, c["text"])})
    return new_comments, ("new_comment" if new_comments else "no_new_comment")


# ---------------------------------------------------------------- 评论：回复 / 发表
def _find_comment_box(page) -> bool:
    """在视频页找到评论输入框并点开。返回是否找到。"""
    try:
        # 评论区可能在右侧面板；先找 textarea / contenteditable
        for sel in ['textarea[placeholder*="评论"]', '[contenteditable="true"]',
                    'textarea', 'input[placeholder*="评论"]']:
            box = page.locator(sel).last
            if box.count():
                box.click()
                page.wait_for_timeout(1200)
                return True
        return False
    except Exception:
        return False


def post_comment(cfg: dict, page, video_url: str, text: str) -> tuple[bool, str]:
    """在视频下发表一条新评论。发送前自动补署名。"""
    ok, info = check_rate_limit(cfg, "comment")
    if not ok:
        return False, info
    text = with_signature(text)
    try:
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if not is_logged_in(page):
            return False, "not_logged_in"
        if not _find_comment_box(page):
            return False, "no_comment_box: 找不到评论输入框"
        box = page.locator('[contenteditable="true"]').last
        if box.count() == 0:
            box = page.locator("textarea").last
        box.click()
        page.keyboard.type(text, delay=random.randint(30, 90))
        page.wait_for_timeout(random.randint(600, 1500))
        # 点发送按钮；没有就 Ctrl+Enter
        sent = False
        for label in ["text=发送", "text=发布", "text=评论"]:
            try:
                btn = page.locator(label).last
                if btn.count():
                    btn.click(timeout=3000)
                    sent = True
                    break
            except Exception:
                continue
        if not sent:
            page.keyboard.press("Control+Enter")
        page.wait_for_timeout(2000)
        done = text[:20] in page.inner_text("body")
        record_sent(cfg, "comment", text, done, {"video": video_url})
        return done, ("sent" if done else "send_not_confirmed")
    except Exception as e:
        record_sent(cfg, "comment", text, False, {"video": video_url, "error": str(e)[:200]})
        return False, f"comment_error: {e}"


def reply_comment(cfg: dict, page, video_url: str, comment_key: str, text: str) -> tuple[bool, str]:
    """回复视频下的某一条评论（按派生 key 找到那条再点它的回复按钮）。只回白名单里的人。发送前自动补署名。"""
    ok, info = check_rate_limit(cfg, "comment")
    if not ok:
        return False, info
    text = with_signature(text)
    try:
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if not is_logged_in(page):
            return False, "not_logged_in"
        items = scrape_comments(page, video_url)
        target = None
        vid = video_url.rstrip("/").split("/")[-1]
        for c in items:
            key = msg_key("cm", c["author"], vid, c["text"], c.get("time_str", ""))
            if key == comment_key:
                target = c
                break
        if target is None:
            return False, f"comment_not_found: 在 {video_url} 下找不到 key={comment_key} 的评论"
        allow = cfg.get("reply_allowlist", [])
        if target["author"] not in allow:
            return False, f"not_in_allowlist: {target['author']} 不在回复白名单里，先让川定"
        # 点该条评论的“回复”按钮
        clicked = False
        for label in [f'text={target["author"]}', "text=回复"]:
            try:
                el = page.locator(label).first
                if el.count():
                    el.click(timeout=3000)
                    page.wait_for_timeout(1500)
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            return False, "no_reply_button: 找不到这条评论的回复按钮"
        if not _find_comment_box(page):
            return False, "no_comment_box: 找不到回复输入框"
        box = page.locator('[contenteditable="true"]').last
        if box.count() == 0:
            box = page.locator("textarea").last
        box.click()
        page.keyboard.type(text, delay=random.randint(30, 90))
        page.wait_for_timeout(random.randint(600, 1500))
        sent = False
        for label in ["text=发送", "text=发布", "text=回复"]:
            try:
                btn = page.locator(label).last
                if btn.count():
                    btn.click(timeout=3000)
                    sent = True
                    break
            except Exception:
                continue
        if not sent:
            page.keyboard.press("Control+Enter")
        page.wait_for_timeout(2000)
        done = text[:20] in page.inner_text("body")
        record_sent(cfg, "comment", text, done,
                    {"video": video_url, "reply_to": target["author"]})
        return done, ("sent" if done else "send_not_confirmed")
    except Exception as e:
        record_sent(cfg, "comment", text, False,
                    {"video": video_url, "error": str(e)[:200]})
        return False, f"reply_comment_error: {e}"


# ---------------------------------------------------------------- 分享
def share_video(cfg: dict, page, video_url: str, target: str, text: str = "") -> tuple[bool, str]:
    """分享视频：target=repost 是转发到自己的动态；target=好友昵称是站内分享给该好友。
    都走网页分享按钮，不调不明接口。附带文字（text）末尾自动补署名：
    分享给好友时，分享成功后把附带文字当作私信发给该好友；转发时若面板里有配文框就填进去，
    没有配文框就只完成转发并如实注明文字没附上。"""
    ok, info = check_rate_limit(cfg, "share")
    if not ok:
        return False, info
    text = with_signature(text) if text else ""
    try:
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if not is_logged_in(page):
            return False, "not_logged_in"
        shared = False
        for label in ["text=分享", "[class*='share']"]:
            try:
                btn = page.locator(label).first
                if btn.count():
                    btn.click(timeout=3000)
                    page.wait_for_timeout(2000)
                    shared = True
                    break
            except Exception:
                continue
        if not shared:
            return False, "no_share_button: 找不到分享按钮"
        if target == "repost":
            for label in ["text=转发", "text=转发视频"]:
                try:
                    btn = page.locator(label).first
                    if btn.count():
                        btn.click(timeout=3000)
                        page.wait_for_timeout(2000)
                        break
                except Exception:
                    continue
            else:
                return False, "no_repost_option: 分享面板里找不到转发"
            note = "shared_repost"
            if text:
                # 转发配文框（有就填，没有就如实注明）
                captioned = False
                try:
                    cap = page.locator('textarea[placeholder*="写"], [contenteditable="true"]').last
                    if cap.count():
                        cap.click()
                        page.keyboard.type(text, delay=random.randint(30, 90))
                        page.wait_for_timeout(800)
                        for label in ["text=发布", "text=发送"]:
                            try:
                                b = page.locator(label).last
                                if b.count():
                                    b.click(timeout=3000)
                                    captioned = True
                                    break
                            except Exception:
                                continue
                except Exception:
                    pass
                note = "shared_repost_with_text" if captioned else \
                    "shared_repost_text_not_attached: 转发成功了，但面板里没找到配文框，附带文字没附上"
            record_sent(cfg, "share", text, True, {"video": video_url, "target": "repost"})
            return True, note
        # 分享给好友：点“分享给好友”，在好友列表里找昵称
        for label in ["text=分享给好友", "text=私信分享"]:
            try:
                btn = page.locator(label).first
                if btn.count():
                    btn.click(timeout=3000)
                    page.wait_for_timeout(2000)
                    break
            except Exception:
                continue
        friend = page.locator(f"text={target}").first
        if friend.count() == 0:
            return False, f"friend_not_found: 分享面板里找不到好友 {target}"
        friend.click()
        page.wait_for_timeout(1500)
        for label in ["text=发送", "text=分享"]:
            try:
                btn = page.locator(label).last
                if btn.count():
                    btn.click(timeout=3000)
                    break
            except Exception:
                continue
        page.wait_for_timeout(2000)
        record_sent(cfg, "share", text, True, {"video": video_url, "target": target})
        if not text:
            return True, "shared_to_friend"
        # 附带文字：分享成功后当作私信发给该好友（川主动发起的分享，不走回复白名单）
        if not open_chat_page(page):
            return True, "shared_to_friend_text_not_sent: 分享成功了，但私信页打不开，附带文字没发出去"
        try:
            item = page.locator(f"text={target}").first
            if item.count() == 0:
                return True, "shared_to_friend_text_not_sent: 分享成功了，但找不到和该好友的会话，附带文字没发出去"
            item.click()
            page.wait_for_timeout(2500)
            box = page.locator('[contenteditable="true"]').last
            if box.count() == 0:
                return True, "shared_to_friend_text_not_sent: 分享成功了，但找不到聊天输入框，附带文字没发出去"
            box.click()
            page.keyboard.type(text, delay=random.randint(30, 90))
            page.wait_for_timeout(random.randint(600, 1500))
            page.keyboard.press("Enter")
            page.wait_for_timeout(1500)
            ok_text = text[:20] in page.inner_text("body")
            return True, ("shared_to_friend_with_text" if ok_text else
                          "shared_to_friend_text_not_confirmed: 分享成功了，附带文字发没发出去没确认")
        except Exception as e:
            return True, f"shared_to_friend_text_error: 分享成功了，附带文字发送出错 {e}"
    except Exception as e:
        record_sent(cfg, "share", "", False, {"video": video_url, "error": str(e)[:200]})
        return False, f"share_error: {e}"


# ---------------------------------------------------------------- 刷视频
def today_watch_count(cfg: dict) -> int:
    """今天已经看了多少条视频（watch-log.jsonl 里今天的记录数）。"""
    p = BASE / "state" / "watch-log.jsonl"
    if not p.exists():
        return 0
    today = time.strftime("%Y-%m-%d")
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        if str(row.get("date", "")) == today:
            n += 1
    return n


def current_video_info(page, index: int = 0, scroll: bool = False) -> dict:
    """读推荐页第 index 张视频卡片的信息（标题、作者、视频链接/ID）。

    抖音网页版推荐页（jingxuan）是卡片瀑布流：每张卡片是
    `.discover-video-card-item[data-aweme-id]`，标题在卡片内
    `span[data-feed-ad-click-refer="title"]`，作者在
    `span[data-feed-ad-click-refer="name"]`（文字形如“@昵称”，
    兜底读卡片封面图 img.discover-video-card-img 的 alt），
    链接是卡片内 `href="//www.douyin.com/video/<id>"`。
    这些是语义属性（data-*），不是随机哈希类名，相对稳定。
    2027-01-02 02:42/02:43 两轮的教训：旧版读 document.body 前 12 行
    文字，拿到的是页面导航（精选/推荐/关注/朋友/我的……），video_id
    全空、链接只是推荐页地址，已废弃。
    卡片流之外（如单个视频页）回退到 URL 里的 /video/<id> + document.title。
    scroll=True 时先把目标卡片滚到视野中央（触发懒加载渲染）。"""
    try:
        info = page.evaluate(
            """(arg) => {
              const idx = arg.idx, doScroll = arg.doScroll;
              const cards = Array.from(document.querySelectorAll('.discover-video-card-item[data-aweme-id]'));
              if (!cards.length) {
                const m = location.href.match(/\\/video\\/(\\d+)/);
                const t = (document.title || '').replace(/\\s*[-_—|]\\s*抖音\\s*$/, '').trim();
                return {url: location.href, video_id: m ? m[1] : '',
                        title: t, author: '', card_count: 0, index: idx,
                        snippet: t};
              }
              if (idx >= cards.length) return {card_count: cards.length, index: idx};
              const card = cards[idx];
              if (doScroll) card.scrollIntoView({block: 'center'});
              const id = card.getAttribute('data-aweme-id') || '';
              const link = card.querySelector('[href*="/video/"]');
              const url = link ? ('https:' + link.getAttribute('href')) : (id ? 'https://www.douyin.com/video/' + id : location.href);
              const titleEl = card.querySelector('span[data-feed-ad-click-refer="title"]');
              const img = card.querySelector('img.discover-video-card-img');
              const title = ((titleEl ? titleEl.innerText : '') || (img ? (img.getAttribute('alt') || '') : '')).trim();
              const nameEl = card.querySelector('span[data-feed-ad-click-refer="name"]');
              const author = (nameEl ? nameEl.innerText : '').replace(/^@/, '').trim();
              return {url: url, video_id: id, title: title, author: author,
                      card_count: cards.length, index: idx,
                      snippet: title + (author ? ' | @' + author : '')};
            }""",
            {"idx": index, "doScroll": scroll},
        )
        return info or {}
    except Exception as e:
        # 别静默吞掉：evaluate 参数错、选择器错都会走到这里，
        # 不记日志的话下一轮又会以为“页面没加载出来”。
        log(f"current_video_info error: {e}")
        return {}


def run_watch(cfg: dict, page, feed: str = "recommend", count: int = 0, anon: bool = False) -> tuple[bool, str]:
    """刷一轮视频：打开推荐/关注页，一条一条看下去，记下看了什么。
    用主号登录态（和私信巡查共用同一个 profile）。看完记进 watch-log，
    并追加到当天学习记录 state/learning/YYYY-MM-DD.md（“看了什么”部分；
    “学到什么”由 worker 看完日志后补写，不上传）。
    未登录时不刷（直接返回 not_logged_in，不记假记录）；anon=True 时
    只测不登录也能看的推荐页（能打开、能翻页就行），记录标 anon，不进学习文件。"""
    browse = cfg.get("browse", {})
    if count <= 0:
        count = int(browse.get("videos_per_round", 10))
    feed_url = {"recommend": "https://www.douyin.com/jingxuan",
                "following": "https://www.douyin.com/follow"}.get(feed, "https://www.douyin.com/jingxuan")
    watch_sec = int(browse.get("watch_seconds_per_video", 10))
    try:
        page.goto(feed_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        if not anon and not is_logged_in(page):
            (BASE / "state" / "browse-needs-login").write_text(str(int(time.time())))
            return False, "not_logged_in: 主号还没登录，先扫码登录"
        if anon:
            log("watch anon round: 未登录测试，不记入学习文件/轮次")
        else:
            (BASE / "state" / "browse-needs-login").unlink(missing_ok=True)
        # 推荐页卡片是异步渲染的：等第一张卡片出现（最多 30 秒）。
        # 一张都没有就不记假记录，直接报错返回（之前 0 条那轮就是
        # 卡片还没渲染出来就急着读，读了个空）。
        feed_ready = False
        for _ in range(15):
            probe = current_video_info(page, 0)
            if probe.get("video_id"):
                feed_ready = True
                break
            page.wait_for_timeout(2000)
        if not feed_ready:
            log("watch: 推荐页 30 秒内没渲染出视频卡片，放弃本轮")
            return False, "watch_error: 推荐页没加载出视频卡片"
        watched: list[dict] = []
        # 推荐页是卡片瀑布流：按卡片序号一张一张看（current_video_info 按
        # index 读卡片）。没有 video_id 的不记（那是没抓到视频的假记录）。
        idx = 0
        missed = 0
        for _ in range(count):
            # 先把目标卡片滚进视野，等懒加载渲染，再读信息
            current_video_info(page, idx, scroll=True)
            page.wait_for_timeout(1500)
            info = current_video_info(page, idx)
            if not info.get("video_id"):
                # 卡片还没加载出来：往下滚一点再试一次（多等几秒）
                try:
                    page.keyboard.press("ArrowDown")
                except Exception:
                    pass
                page.wait_for_timeout(4000)
                info = current_video_info(page, idx)
                if not info.get("video_id"):
                    missed += 1
                    log(f"watch: 第 {idx + 1} 张卡片抓不到视频信息（已加载 {info.get('card_count', 0)} 张），missed={missed}")
                    if missed >= 3:
                        log(f"watch: 连续 3 次抓不到，提前结束（已看 {len(watched)} 条）")
                        break
                    continue
            page.wait_for_timeout(watch_sec * 1000)
            row = {"date": time.strftime("%Y-%m-%d"),
                   "time": time.strftime("%H:%M:%S"),
                   "feed": feed, "video_id": info.get("video_id", ""),
                   "url": info.get("url", ""),
                   "title": info.get("title", ""), "author": info.get("author", ""),
                   "snippet": info.get("snippet", ""),
                   "anon": bool(anon)}
            watched.append(row)
            append_jsonl("state/watch-log.jsonl", row)
            idx += 1
            try:
                page.keyboard.press("ArrowDown")
            except Exception:
                pass
            page.wait_for_timeout(2500)
        if anon:
            # 免登录测试不记轮次、不进学习文件（那是主号的学习记录）。
            log(f"watch anon round done: feed={feed} watched={len(watched)}")
            return True, f"watched {len(watched)} videos (feed={feed}, anon)"
        (BASE / "state" / "last_watch").write_text(str(int(time.time())))
        # 追加到当天学习记录
        day = time.strftime("%Y-%m-%d")
        learn_file = BASE / "state" / "learning" / f"{day}.md"
        learn_file.parent.mkdir(exist_ok=True)
        with open(learn_file, "a", encoding="utf-8") as f:
            f.write(f"\n## {time.strftime('%H:%M')} 刷视频（{feed}，{len(watched)} 条）\n")
            for w in watched:
                f.write(f"- {w.get('snippet', '')[:120]}（{w.get('url', '')}）\n")
            f.write("\n学到什么：（worker 看完上面内容后补写）\n")
        log(f"watch round done: feed={feed} watched={len(watched)}")
        return True, f"watched {len(watched)} videos (feed={feed})"
    except Exception as e:
        return False, f"watch_error: {e}"


def like_video(cfg: dict, page, video_url: str) -> tuple[bool, str]:
    """给指定视频点赞。走网页点赞按钮。限速每小时 30 次。"""
    ok, info = check_rate_limit(cfg, "like")
    if not ok:
        return False, info
    try:
        page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if not is_logged_in(page):
            return False, "not_logged_in"
        liked = False
        for label in ["text=点赞", "[class*='like']", "[class*='praise']"]:
            try:
                btn = page.locator(label).first
                if btn.count():
                    btn.click(timeout=3000)
                    page.wait_for_timeout(1500)
                    liked = True
                    break
            except Exception:
                continue
        record_sent(cfg, "like", "", liked, {"video": video_url})
        return liked, ("liked" if liked else "no_like_button: 找不到点赞按钮")
    except Exception as e:
        record_sent(cfg, "like", "", False, {"video": video_url, "error": str(e)[:200]})
        return False, f"like_error: {e}"


# ---------------------------------------------------------------- 登录
def do_login(cfg: dict) -> int:
    """扫码登录：打开抖音首页，点登录，截图二维码等川扫（最多 240 秒）。
    成功后顺便找自己的主页地址存进 config。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺 playwright：先装依赖（见 install.sh）")
        return 2
    (BASE / "state").mkdir(exist_ok=True)
    login_kw: dict = {}
    proxy = proxy_config()
    if proxy:
        login_kw["proxy"] = proxy
    if not acquire_browser_lock(120):
        print("browser_busy: 浏览器正被另一轮巡查/刷视频占用，稍后再试", flush=True)
        return 5
    try:
        return _do_login_inner(cfg, login_kw)
    finally:
        release_browser_lock()


def _do_login_inner(cfg: dict, login_kw: dict) -> int:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = pw.firefox.launch_persistent_context(
            str(BASE / cfg["profile_dir"]),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
                  "--disable-extensions", "--mute-audio"],
            viewport={"width": 1100, "height": 750},
            locale="zh-CN",
        ignore_https_errors=True,
            **login_kw,
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        for btn in ["text=登录", "text=扫码登录"]:
            try:
                if page.locator(btn).count():
                    page.locator(btn).first.click(timeout=3000)
                    # 二维码是另外请求的，3 秒常拍到还没加载完的空框，等 10 秒再截
                    page.wait_for_timeout(10000)
                    break
            except Exception:
                pass
        shot = BASE / "state" / "login-qr.png"
        page.screenshot(path=str(shot))
        print(f"QR_SCREENSHOT {shot}", flush=True)
        log(f"login QR saved to {shot}, waiting for scan (240s)")
        deadline = time.time() + 240
        first_loop = True
        saw_verification = False
        while time.time() < deadline:
            page.wait_for_timeout(5000)
            if first_loop:
                # 再补截一次：第一次截的时候二维码可能还在加载，覆盖成更新的图
                first_loop = False
                try:
                    page.screenshot(path=str(shot))
                    print(f"QR_SCREENSHOT {shot} (refresh)", flush=True)
                except Exception:
                    pass
            try:
                body = page.inner_text("body")
            except Exception:
                body = ""
            nick = cfg["account"]["nickname"]
            if "身份验证" in body or "为保障账号安全" in body:
                # 扫码认出了账号，但抖音要身份验证（短信验证码/登录密码），还没真正登上。
                # 不是 LOGIN_OK：保存现场截图，继续等（她可能在手机 APP 里完成验证后这边就通了），
                # 超时还没通就报 NEEDS_VERIFICATION，不谎报登上。
                saw_verification = True
                page.screenshot(path=str(BASE / "state" / "login-verify.png"))
                if not getattr(_do_login_inner, "_verify_reported", False):
                    _do_login_inner._verify_reported = True
                    log("login needs identity verification (身份验证 modal), waiting for it to clear")
                    print("NEEDS_VERIFICATION", flush=True)
                page.screenshot(path=str(shot))  # 刷新二维码截图
                continue
            if nick in body and is_logged_in(page):
                # 昵称在正文里 + 没有任何登录标记，才算真的登上。
                # 光昵称在正文里不够：身份验证弹窗里也会显示昵称。
                page.screenshot(path=str(BASE / "state" / "login-ok.png"))
                print("LOGIN_OK", flush=True)
                log("login OK, discovering profile URL")
                url = discover_profile(cfg, page)
                log(f"profile URL: {url or '(not found, set config.profile_url manually)'}")
                ctx.close()
                return 0
            page.screenshot(path=str(shot))  # 刷新二维码截图（二维码会过期）
        if saw_verification:
            print("NEEDS_VERIFICATION", flush=True)
            log("login timed out at identity verification (扫码已认出账号，但身份验证没完成)")
            ctx.close()
            return 4
        print("LOGIN_TIMEOUT", flush=True)
        log("login timed out after 240s (no scan)")
        ctx.close()
        return 3


# ---------------------------------------------------------------- 主流程
def run_poll(cfg: dict) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"new": False, "reason": "no_playwright", "messages": [], "comments": []},
                         ensure_ascii=False))
        return 2
    seen = load_seen(cfg)
    messages: list[dict] = []
    comments: list[dict] = []
    reason = "ok"
    try:
        pw, ctx = launch_context(cfg, lock_timeout=10)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            messages, reason = poll_dms(cfg, page, seen)
        except Exception as e:
            log(f"poll_dms error: {e}")
            reason = f"dm_error: {e}"
            messages = []
        if reason == "not_logged_in":
            comments = []
        else:
            # 评论查得慢：距离上次评论检查不到 240 秒就跳过这轮
            last_cm = 0
            cm_state = BASE / "state" / "last_comment_check"
            if cm_state.exists():
                try:
                    last_cm = int(cm_state.read_text().strip() or 0)
                except Exception:
                    last_cm = 0
            if time.time() - last_cm >= 240:
                try:
                    comments, cm_reason = poll_comments(cfg, page, seen)
                    cm_state.write_text(str(int(time.time())))
                    if cm_reason not in ("new_comment", "no_new_comment"):
                        log(f"poll_comments note: {cm_reason}")
                except Exception as e:
                    log(f"poll_comments error: {e}")
            else:
                comments = []
        close_context(pw, ctx)
    except BrowserBusy:
        print(json.dumps({"new": False, "reason": "browser_busy",
                          "messages": [], "comments": []}, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"new": False, "reason": f"browser_error: {e}",
                          "messages": [], "comments": []}, ensure_ascii=False))
        return 1
    save_seen(cfg, seen)
    # 新发现的写进 inbox（worker 被叫醒后从这里读，比只看 hook payload 更稳）
    for m in messages:
        append_jsonl("state/inbox.jsonl", {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **m})
    for c in comments:
        append_jsonl("state/inbox.jsonl", {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **c})
    new = bool(messages or comments)
    if not new:
        out_reason = reason
    elif any(m.get("kind") == "video_share" for m in messages):
        out_reason = "new_video_share"
    elif messages:
        out_reason = "new_dm"
    else:
        out_reason = "new_comment"
    result = {"new": new, "reason": out_reason,
              "messages": messages, "comments": comments}
    print(json.dumps(result, ensure_ascii=False))
    return 0


def run_send(cfg: dict, mode: str, args) -> int:
    """worker 的手：在网页版里执行一次发送/刷视频。分工铁律：发送动作只能由
    worker 显式带 --worker 发起，巡查/hook 永远不调这里；没有 --worker 就拒绝。"""
    if not getattr(args, "worker", False):
        print(json.dumps({"ok": False,
                          "info": "worker_only: 发送/刷视频只能由 worker 在网页版里发起（带 --worker），巡查脚本不自动发"},
                         ensure_ascii=False))
        return 4
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺 playwright：先装依赖（见 install.sh）")
        return 2
    try:
        pw, ctx = launch_context(cfg, lock_timeout=60)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if mode == "reply-dm":
            ok, info = send_dm(cfg, page, args.to, args.text)
        elif mode == "reply-comment":
            ok, info = reply_comment(cfg, page, args.video, args.comment_key, args.text)
        elif mode == "comment":
            ok, info = post_comment(cfg, page, args.video, args.text)
        elif mode == "share":
            ok, info = share_video(cfg, page, args.video, args.target, args.text)
        elif mode == "like":
            ok, info = like_video(cfg, page, args.video)
        elif mode == "watch":
            ok, info = run_watch(cfg, page, args.feed or "recommend", args.count or 0, anon=getattr(args, "anon", False))
        else:
            ok, info = False, f"unknown send mode {mode}"
        close_context(pw, ctx)
    except BrowserBusy:
        ok, info = False, "browser_busy: 浏览器正被另一轮巡查/刷视频占用，稍后再试"
    except Exception as e:
        ok, info = False, f"browser_error: {e}"
    print(json.dumps({"ok": ok, "info": info}, ensure_ascii=False))
    return 0 if ok else 1


def run_dump_dom(cfg: dict, url: str) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺 playwright：先装依赖（见 install.sh）")
        return 2
    out = BASE / "state" / "dump-dom.html"
    dump_kw: dict = {}
    proxy = proxy_config()
    if proxy:
        dump_kw["proxy"] = proxy
    if not acquire_browser_lock(30):
        print("browser_busy", flush=True)
        return 5
    try:
        with sync_playwright() as pw:
            ctx = pw.firefox.launch_persistent_context(
                str(BASE / cfg["profile_dir"]), headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--mute-audio"],
                viewport={"width": 1100, "height": 750}, locale="zh-CN",
            ignore_https_errors=True,
                **dump_kw)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
            out.write_text(page.content(), encoding="utf-8")
            print(f"DUMPED {out} url={page.url} logged_in={is_logged_in(page)}")
            ctx.close()
    finally:
        release_browser_lock()
    return 0


def selftest(cfg: dict) -> int:
    # 不联网：去重 key、限速计数、白名单、配置校验、署名
    assert msg_key("dm", "A", "", "你好") == msg_key("dm", "A", "", "你好")
    assert msg_key("dm", "A", "", "你好") != msg_key("dm", "A", "", "你好呀")
    assert msg_key("dm", "A", "", "你好") != msg_key("cm", "A", "123", "你好")
    assert with_signature("你好呀") == "你好呀\n——由小小瑶代为回复"
    assert with_signature("你好呀\n——由小小瑶代为回复") == "你好呀\n——由小小瑶代为回复"
    assert with_signature("") == ""
    assert with_signature("  ") == ""
    # @我的评论判定（按配置里的昵称/抖音号，不写死具体账号）
    nick = cfg.get("account", {}).get("nickname", "")
    did = cfg.get("account", {}).get("douyin_id", "")
    assert nick and is_mention_of_me(cfg, f"@{nick} 你好呀")
    assert did and is_mention_of_me(cfg, f"hi @{did}")
    assert not is_mention_of_me(cfg, "@别人 你好呀")
    assert not is_mention_of_me(cfg, "你好呀，没有艾特")
    # 别人分享来的视频和纯文字私信去重 key 不一样
    assert msg_key("video_share", "A", "https://www.douyin.com/video/123", "[视频]") != \
        msg_key("dm", "A", "", "[视频]")
    assert msg_key("video_share", "A", "https://www.douyin.com/video/123", "[视频]") == \
        msg_key("video_share", "A", "https://www.douyin.com/video/123", "[视频]")
    acct = cfg.get("account", {})
    assert acct.get("douyin_id"), "config.account.douyin_id 不能为空"
    assert acct.get("nickname"), "config.account.nickname 不能为空"
    assert acct["douyin_id"] not in cfg.get("blocked_accounts", []), \
        "account.douyin_id 在 blocked_accounts 里，拒绝运行"
    browse = cfg.get("browse", {})
    assert int(browse.get("round_interval_min", 30)) >= 5, "browse.round_interval_min 太小"
    assert int(browse.get("videos_per_round", 10)) >= 1, "browse.videos_per_round 至少 1"
    assert int(browse.get("daily_cap", 120)) >= 1, "browse.daily_cap 至少 1"
    assert int(browse.get("watch_seconds_per_video", 10)) >= 3, "browse.watch_seconds_per_video 太短"
    # 刷视频不走单独账号：和私信巡查共用主号登录态，所以 browse 里不设账号字段
    assert "account_douyin_id" not in browse and "account_nickname" not in browse, \
        "browse 不设单独账号，用主号"
    assert today_watch_count(cfg) >= 0
    ok, _ = check_rate_limit(cfg, "dm")
    assert ok, "rate limit should pass on fresh state"
    print("selftest ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True,
                    choices=["poll", "reply-dm", "reply-comment", "comment",
                             "share", "like", "watch", "login", "selftest", "dump-dom"])
    ap.add_argument("--to", default="")
    ap.add_argument("--text", default="")
    ap.add_argument("--video", default="")
    ap.add_argument("--comment-key", default="")
    ap.add_argument("--target", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--feed", default="recommend")
    ap.add_argument("--count", type=int, default=0)
    ap.add_argument("--anon", action="store_true",
                    help="watch 免登录测试：不登录也能看的推荐页，不记轮次/学习文件")
    ap.add_argument("--worker", action="store_true",
                    help="worker 发起的发送/刷视频动作（巡查脚本不自动发，没有这个标志发送模式会拒绝）")
    a = ap.parse_args()
    cfg = load_cfg()
    # 安全拦截：配置的登录号绝不能在 blocked_accounts 里
    acct_id = cfg.get("account", {}).get("douyin_id", "")
    if acct_id and acct_id in cfg.get("blocked_accounts", []):
        print(f"refused: account {acct_id} is in blocked_accounts", file=sys.stderr)
        return 4
    if a.mode == "selftest":
        return selftest(cfg)
    if a.mode == "login":
        return do_login(cfg)
    if a.mode == "poll":
        return run_poll(cfg)
    if a.mode == "dump-dom":
        return run_dump_dom(cfg, a.url)
    return run_send(cfg, a.mode, a)


if __name__ == "__main__":
    sys.exit(main())
