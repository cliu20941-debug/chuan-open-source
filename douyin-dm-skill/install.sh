#!/bin/bash
# 抖音私信 + 评论巡查：装依赖（venv + playwright + firefox）。
# 在本机（Muse VM）执行；不绑卡不付费，不碰微信/QQ。
# 注意：用 Firefox 不用 Chromium——这台 VM 的出口代理做 TLS 中间人拦截，
# Chromium 建不起 CONNECT 隧道，Firefox 加 ignore_https_errors 才能通。
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/playwright install firefox
echo "装好。首次登录（需本人扫码/短信）：.venv/bin/python douyin_dm.py --mode login"
echo "只读查一次：.venv/bin/python douyin_dm.py --mode poll"
