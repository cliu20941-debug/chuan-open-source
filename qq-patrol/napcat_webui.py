#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NapCat WebUI 会话客户端 — OneBot 调用走 WebUI 后端的 Debug 代理.
(与 ~/workspace/qq-qzone/napcat_webui.py 同逻辑的移植版, 仅用标准库.)

根因 (2026-12-31 实测, 从 WebUI 前端 JS 扒出来的, 不是猜的):
  * Railway 日志里的 WebUI token 只是"登录 WebUI 的凭证", 不能直接当 Bearer 调 OneBot.
    它要先换会话凭证: SHA256(token + ".napcat") -> POST /api/auth/login
    -> data.Credential (base64 会话凭证).
  * POST {host}/api 不是 OneBot 入口: 带有效会话凭证调它回 404 "Cannot POST /api",
    带裸 WebUI token 调它回 {"code":-1,"message":"Unauthorized"}.
  * 浏览器里 WebUI"接口调试"走的链路 (已实测):
      POST /api/Debug/create (Bearer Credential)
        -> {"code":0, "data":{"adapterName":"debug-primary", ...}}
      POST /api/Debug/call/<adapter> {"action":..., "params":...} (Bearer Credential)
        -> {"code":0, "data": <OneBot 原样响应 {status, retcode, data}>}
        不支持的 action 回 {"code":-1, "message":"不支持的 API: <action>"}.
  * OneBot HTTP 直连在 :3000 端口, Railway 只暴露 443, 外面够不着, 只能走上面这条代理.

Token: 只从环境变量 NAPCAT_TOKEN 读. 绝不写进代码、日志或回报.
在 GitHub Actions 里, 它来自 Secrets NAPCAT_WEBUI_TOKEN.
每次进程启动都重新 login + create, 不把会话凭证存磁盘.
"""
import hashlib
import json
import os
import urllib.request
import urllib.error


class AuthError(Exception):
    pass


class ApiError(Exception):
    pass


class NapcatWebUI:
    def __init__(self, api_base, token_path=None):
        self.api_base = api_base.rstrip("/")
        self.token_path = token_path
        self._cred = None
        self._adapter = None

    def _get_token(self):
        tok = os.environ.get("NAPCAT_TOKEN", "").strip()
        if tok:
            return tok
        if self.token_path:
            try:
                with open(self.token_path, "r", encoding="utf-8") as f:
                    tok = f.read().strip()
            except FileNotFoundError:
                raise AuthError("Token 文件不存在: %s" % self.token_path)
            if not tok:
                raise AuthError("Token 文件为空: %s" % self.token_path)
            return tok
        raise AuthError("没有可用的 NAPCAT_TOKEN (环境变量未设)")

    def _post(self, path, payload, cred=None, timeout=20):
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.api_base + path, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        if cred:
            req.add_header("Authorization", "Bearer " + cred)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            raise ApiError("HTTP %s 调 %s 失败" % (e.code, path))
        except Exception as e:
            raise ApiError("网络错误调 %s: %s" % (path, e))
        try:
            return json.loads(raw)
        except Exception:
            raise ApiError("调 %s 返回的不是 JSON: %s" % (path, raw[:200]))

    def _login(self):
        token = self._get_token()
        h = hashlib.sha256((token + ".napcat").encode("utf-8")).hexdigest()
        resp = self._post("/api/auth/login", {"hash": h}, timeout=15)
        if not isinstance(resp, dict) or resp.get("code") != 0:
            raise AuthError("WebUI 登录失败")
        data = resp.get("data") or {}
        cred = data.get("Credential") if isinstance(data, dict) else None
        if not cred:
            raise AuthError("WebUI 登录未返回 Credential")
        self._cred = cred
        self._adapter = None
        return cred

    def _ensure_adapter(self):
        if self._adapter:
            return self._adapter
        if not self._cred:
            self._login()
        resp = self._post("/api/Debug/create", {}, cred=self._cred, timeout=15)
        if not isinstance(resp, dict) or resp.get("code") != 0:
            raise ApiError("创建 Debug 适配器失败")
        data = resp.get("data") or {}
        name = data.get("adapterName") if isinstance(data, dict) else None
        if not name:
            raise ApiError("创建 Debug 适配器未返回 adapterName")
        self._adapter = name
        return name

    def call(self, action, params=None, timeout=20):
        """调一次 OneBot action, 返回 OneBot 响应的 data 字段.
        Unauthorized 时自动重新登录并重试一次; 其余失败抛 ApiError."""
        for attempt in range(2):
            try:
                adapter = self._ensure_adapter()
                resp = self._post("/api/Debug/call/" + adapter,
                                  {"action": action, "params": params or {}},
                                  cred=self._cred, timeout=timeout)
            except AuthError:
                raise
            if not isinstance(resp, dict) or "code" not in resp:
                raise ApiError("调 %s 返回格式不对" % action)
            if resp.get("code") == -1:
                msg = str(resp.get("message", ""))
                if "Unauthorized" in msg and attempt == 0:
                    self._cred = None
                    self._adapter = None
                    continue
                if "Unauthorized" in msg:
                    raise AuthError("会话凭证失效 (Unauthorized), 重新登录后仍失败")
                raise ApiError("调 %s 被拒: %s" % (action, msg))
            if resp.get("code") != 0:
                raise ApiError("调 %s 被拒" % action)
            inner = resp.get("data")
            if isinstance(inner, dict) and inner.get("status") == "failed":
                raise ApiError("调 %s 被拒: retcode=%s" % (action, inner.get("retcode")))
            if isinstance(inner, dict) and "data" in inner:
                return inner["data"]
            return inner
        raise ApiError("调 %s 失败: 重试后仍未成功" % action)
