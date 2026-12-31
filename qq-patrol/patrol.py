#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QQ 私聊巡查 — GitHub Actions 版.

干什么: 每轮查一次川 (QQ 2261363523) 有没有给 QQ 小号 (1847754559) 发新私聊,
有就立刻回一句固定的"收到啦"顶住, 并把这条消息记进 state.json 排队,
等小小瑶那边的 10 分钟巡查来正式回. 没有新消息就什么都不做.

为什么不直接在这里正式回: 这个工具自己不会像小小瑶这样聊天.
正式回复仍由小小瑶的巡查 (本地 ~/workspace/qq-patrol/qq_patrol.py, 每 10 分钟)
读 state.json 的排队来回. 详见本目录 README.md 的"分工与交接".

触发: GitHub Actions 定时每 5 分钟 (GitHub 定时最短就是 5 分钟, 1 分钟做不到),
外加 workflow_dispatch 手动触发, 以及 repository_dispatch (qq-private-message,
给二期 qq-relay 事件触发留的口子, 见 README).

只回川一个人: 只认 sender.user_id == 2261363523 且 message_type == private.
按 msgId 去重: 回过 / 已在排队的绝不再回. 发送拿不到 message_id 就按失败处理,
不记账, 下一轮再试.

隐私红线 (这个仓库是公开的, Actions 日志所有人都能看):
  * 日志和 state.json 里绝不出现消息内容, 只记 msgId 和时间戳.
  * state.json 只存 {"acked": {msgId: {time, ack_at, ack_msg_id}},
    "replied": {msgId: time}}; 超过 7 天的条目每轮清理掉.
  * Token 只从环境变量 NAPCAT_TOKEN 读 (Actions 里来自 Secrets NAPCAT_WEBUI_TOKEN),
    绝不写进代码、日志、state.json 或汇报.

读消息的路 (2026-12-31 实测):
  get_recent_contact (走 NapCat WebUI Debug 代理, 见 napcat_webui.py),
  只看得到每个会话的最新一条; 一轮内连发多条时只能看到最新那条,
  中间的可能漏掉 — 这是这条路的固有限制, 不是 bug.
  get_msg_history / get_private_msg_history 在此适配器上都不支持.

用法:
  python3 patrol.py --mode run       # 正式跑一轮 (会发"收到啦"、会改 state.json)
  python3 patrol.py --mode dry-run   # 只读不发、不改 state, 看到新消息会报 would_ack
  python3 patrol.py --mode selftest  # 不联网, 测解析/去重/归属逻辑

退出码: 0 成功/无新消息; 1 接口或网络失败 (重试后仍失败) 或发送失败; 2 token 缺失/失效.
"""
import json
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "state.json")

TARGET_UIN = 2261363523
SELF_UIN = 1847754559
API_BASE = os.environ.get("NAPCAT_WEBUI_URL", "").strip() or \
    "https://napcat-production-9cfa8a06.up.railway.app"

ACK_TEXT = "收到啦，小小瑶一会儿就回你哦 ✨"
ACK_PREFIX = "收到啦"

RETRIES = 5
RETRY_SLEEP = 5
MAX_ENTRIES = 200
RETENTION_DAYS = 7

sys.path.insert(0, BASE)
from napcat_webui import NapcatWebUI, AuthError, ApiError

_NC = NapcatWebUI(api_base=API_BASE, token_path=None)

_REPLY_CQ = re.compile(r"\[CQ:reply,id=(\d+)\]")


def log(obj):
    # 只记 msgId / 时间 / 动作, 绝不记消息内容 (Actions 日志是公开的).
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    if not isinstance(s, dict):
        s = {}
    if not isinstance(s.get("acked"), dict):
        s["acked"] = {}
    if not isinstance(s.get("replied"), dict):
        s["replied"] = {}
    return s


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)


def prune(state):
    """只留最近 7 天、每类最多 200 条: state 是公开仓库里的文件, 别让它越长越大."""
    now = int(time.time())
    cutoff = now - RETENTION_DAYS * 86400
    for key in ("acked", "replied"):
        d = state.get(key, {})
        items = []
        for mid, v in d.items():
            ts = v.get("time") if isinstance(v, dict) else v
            try:
                ts = int(ts)
            except Exception:
                ts = 0
            if ts >= cutoff:
                items.append((ts, mid, v))
        items.sort()
        state[key] = {mid: v for _, mid, v in items[-MAX_ENTRIES:]}


def oldest_unreplied(state):
    """排队里最老的一条还没正式回的消息, 没有返回 None."""
    acked = state.get("acked", {})
    replied = state.get("replied", {})
    cands = [(v.get("time", 0), mid) for mid, v in acked.items()
             if mid not in replied and isinstance(v, dict)]
    if not cands:
        return None
    cands.sort()
    return cands[0][1]


def extract_text(lastest):
    raw = lastest.get("raw_message") or ""
    msg = lastest.get("message")
    if isinstance(msg, str):
        return msg, raw
    if isinstance(msg, list):
        parts = []
        for seg in msg:
            if isinstance(seg, dict) and seg.get("type") == "text":
                parts.append((seg.get("data") or {}).get("text", ""))
        if parts:
            return "".join(parts), raw
    return raw, raw


def parse_reply_id(lastest):
    """这条消息是不是引用回复, 引用了哪条消息 (msgId 或 None).
    认两种写法: CQ 字符串 [CQ:reply,id=...], 或消息段数组里的 reply 段."""
    raw = lastest.get("raw_message") or ""
    m = _REPLY_CQ.search(raw)
    if m:
        return m.group(1)
    msg = lastest.get("message")
    if isinstance(msg, list):
        for seg in msg:
            if isinstance(seg, dict) and seg.get("type") == "reply":
                rid = (seg.get("data") or {}).get("id")
                if rid:
                    return str(rid)
    return None


def find_chuan_session(contacts):
    if not isinstance(contacts, list):
        return None, None
    for entry in contacts:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("peerUin", "")) != str(TARGET_UIN):
            continue
        if entry.get("chatType") not in (None, 1, "1"):
            continue
        lastest = entry.get("lastestMsg")
        if not isinstance(lastest, dict):
            return entry, None
        return entry, lastest
    return None, None


def latest_from_chuan(contacts):
    """川发来的最新一条私聊 dict, 或 None (没有 / 最新是小号自己发的 / 不是私聊)."""
    entry, lastest = find_chuan_session(contacts)
    if entry is None or lastest is None:
        return None
    if str(lastest.get("message_type", "")) != "private":
        return None
    sender = lastest.get("sender") or {}
    try:
        sender_uin = int(sender.get("user_id", 0))
    except Exception:
        sender_uin = 0
    if sender_uin != TARGET_UIN:
        return None
    msg_id = str(entry.get("msgId") or lastest.get("message_id") or "")
    if not msg_id:
        return None
    try:
        ts = int(lastest.get("time") or entry.get("msgTime") or 0)
    except Exception:
        ts = 0
    text, raw = extract_text(lastest)
    return {"msg_id": msg_id, "time": ts, "text": text, "raw_message": raw,
            "sender_uin": sender_uin}


def call_with_retry(action, params, attempts=None, timeout=30):
    """只对读操作安全重试; 发送类调用不要用这个 (可能重复发)."""
    last_err = None
    for i in range(attempts or RETRIES):
        try:
            return _NC.call(action, params, timeout=timeout)
        except AuthError:
            raise
        except Exception as e:
            last_err = e
            if i + 1 < (attempts or RETRIES):
                time.sleep(RETRY_SLEEP)
    raise ApiError("调 %s 重试 %d 次后仍失败: %s" % (action, attempts or RETRIES, last_err))


def do_run(dry=False):
    try:
        contacts = call_with_retry("get_recent_contact", {})
    except AuthError as e:
        log({"ok": False, "error": "auth_fail", "detail": str(e)[:200]})
        return 2
    except ApiError as e:
        log({"ok": False, "error": "api_fail", "detail": str(e)[:200]})
        return 1
    msg = latest_from_chuan(contacts)
    state = load_state()
    changed = False
    out = {"ok": True, "acked": None, "marked_replied": [], "already": None}
    if msg is not None:
        mid = msg["msg_id"]
        if mid in state["replied"]:
            out["already"] = "replied"
        elif mid in state["acked"]:
            out["already"] = "acked"
        elif dry:
            out["would_ack"] = mid
            log({"mode": "dry-run", "would_ack": mid})
        else:
            sent = None
            send_err = None
            try:
                data = _NC.call("send_private_msg",
                                {"user_id": TARGET_UIN, "message": ACK_TEXT},
                                timeout=30)
                if isinstance(data, dict):
                    sent = data.get("message_id")
            except Exception as e:
                send_err = e
            if sent is None:
                log({"ok": False, "error": "ack_send_fail", "msg_id": mid,
                     "detail": str(send_err)[:200] if send_err else "no message_id"})
                return 1
            state["acked"][mid] = {"time": msg["time"],
                                   "ack_at": int(time.time()),
                                   "ack_msg_id": str(sent)}
            changed = True
            out["acked"] = mid
            log({"mode": "run", "acked": mid, "ack_msg_id": str(sent)})
    else:
        # 最新一条是小号自己发的: 看它是不是对某条排队消息的正式回复 (只认引用回复).
        # 不认纯文本小号消息: 早报图、手动发的消息都会被误认, 代价是引用失败走纯文本回
        # 的那条会在 state 里多留几天, 但绝不会重复回.
        _, lastest = find_chuan_session(contacts)
        if isinstance(lastest, dict):
            sender = lastest.get("sender") or {}
            try:
                sender_uin = int(sender.get("user_id", 0))
            except Exception:
                sender_uin = 0
            if sender_uin == SELF_UIN:
                quoted = parse_reply_id(lastest)
                if quoted and quoted in state["acked"] \
                        and quoted not in state["replied"]:
                    state["replied"][quoted] = int(time.time())
                    changed = True
                    out["marked_replied"].append(quoted)
                    log({"mode": "run", "marked_replied": quoted})
    if changed:
        prune(state)
        save_state(state)
    log(out)
    return 0


def do_selftest():
    """不联网: 用 2026-12-31 实测的 get_recent_contact 样本测解析/去重/归属."""
    fails = []
    sample = [
        {"peerUin": "2261363523", "remark": "刘宏川", "chatType": 1,
         "msgId": "7725228805294423181", "msgTime": "1798669995",
         "lastestMsg": {"self_id": 1847754559, "user_id": 2261363523,
                        "time": 1798669995, "message_type": "private",
                        "sender": {"user_id": 2261363523, "nickname": "x"},
                        "raw_message": "收到了",
                        "message": [{"type": "text", "data": {"text": "收到了"}}]}},
        {"peerUin": "1091474164", "chatType": 2, "msgId": "7725042124220602526",
         "msgTime": "1798626529",
         "lastestMsg": {"self_id": 1847754559, "user_id": 371497951,
                        "time": 1798626529, "message_type": "group",
                        "sender": {"user_id": 371497951},
                        "raw_message": "群消息",
                        "message": [{"type": "text", "data": {"text": "群消息"}}]}},
    ]
    m = latest_from_chuan(sample)
    if not m or m["msg_id"] != "7725228805294423181" or m["text"] != "收到了":
        fails.append("应读到川的'收到了', 得到: %s" % (m,))
    sample2 = [dict(sample[0], lastestMsg=dict(
        sample[0]["lastestMsg"],
        sender={"user_id": 1847754559, "nickname": "泪难誓真心"}))]
    if latest_from_chuan(sample2) is not None:
        fails.append("小号自己发的最新一条应被忽略")
    # 引用回复解析: CQ 字符串和段数组两种写法
    if parse_reply_id({"raw_message": "[CQ:reply,id=12345]好的",
                       "message": "x"}) != "12345":
        fails.append("CQ 字符串引用解析失败")
    if parse_reply_id({"raw_message": "",
                       "message": [{"type": "reply", "data": {"id": "67890"}},
                                   {"type": "text", "data": {"text": "好"}}]}) != "67890":
        fails.append("段数组引用解析失败")
    if parse_reply_id({"raw_message": "普通文本", "message": "普通文本"}) is not None:
        fails.append("普通文本不应被认作引用")
    # 去重与归属
    st = {"acked": {"111": {"time": 100, "ack_at": 101, "ack_msg_id": "999"},
                    "222": {"time": 200, "ack_at": 201, "ack_msg_id": "998"}},
          "replied": {}}
    if oldest_unreplied(st) != "111":
        fails.append("oldest_unreplied 应返回最老的 111")
    st["replied"]["111"] = 300
    if oldest_unreplied(st) != "222":
        fails.append("111 已回后 oldest 应为 222")
    st["replied"]["222"] = 301
    if oldest_unreplied(st) is not None:
        fails.append("都回了 oldest 应为 None")
    if fails:
        print(json.dumps({"selftest": "FAIL", "fails": fails}, ensure_ascii=False))
        return 1
    print(json.dumps({"selftest": "ok",
                      "checks": ["读到川的最新私聊", "忽略小号自己发的",
                                 "CQ 字符串引用解析", "段数组引用解析",
                                 "普通文本不认引用", "排队最老优先"]},
                     ensure_ascii=False))
    return 0


def main():
    args = sys.argv[1:]
    mode = "run"
    if "--mode" in args:
        mode = args[args.index("--mode") + 1]
    if mode == "run":
        return do_run(dry=False)
    if mode == "dry-run":
        return do_run(dry=True)
    if mode == "selftest":
        return do_selftest()
    print("未知 mode: %s (run/dry-run/selftest)" % mode)
    return 2


if __name__ == "__main__":
    sys.exit(main())
