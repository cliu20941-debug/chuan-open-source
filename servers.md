# 服务器清单（2026-12-30）

只写参数名和公开信息，不写任何秘密值。秘密只存在各服务的环境变量里。

## 在用

| 服务 | 用途 | 地区 / 套餐 | 说明 |
| --- | --- | --- | --- |
| Back4app `chuan-homepage`（Gmail 账号 cliu20941@gmail.com） | 个人网站后端：用户、验证码、文案收藏 | 美国东区 / Free，Parse 8.6.117，MongoDB 8.0 | 主用套；163 邮箱那套同名应用只作备用，不再部署 |
| Railway 项目 `diligent-elegance`（新加坡） | NapCat QQ 小号、QQ 中继、Parse 转发 | Trial，约 2027-01-27 到期 | QQ 小号固定在这个 NapCat，不重启、不换区、不在别处登录 |
| GitHub Pages `chuan-homepage` | 个人网站前端 | 免费 | https://cliu20941-debug.github.io/chuan-homepage/ |
| Kaggle（liuchuanai） | 视频制作 | 免费，GPU 30 小时/周、TPU 20 小时/周 | — |
| Altare `learning-server` | OpenClaw + 微信 ClawBot | 荷兰阿姆斯特丹 / Always Free $0，未绑卡 | 归属待定；微信通道已恢复 |

## 备用 / 待审核

- Back4app 163 邮箱那套：保存作备用，不删除，不再部署。
- Render：已注册验证，未绑卡，没在用。
- Hugging Face：只能建 Static Space。
- serv00：已提交，等审核（最长 72 小时）。
- 域名 `liuhongchuan.eu.org`：eu.org 人工审核中；通过后绑 GitHub Pages。
- Vertex Nodes：150/400 BOLTs，攒够开 1GB VPS Nano 挂 QQ。
- Discord Orb：200 奖励未领，截止 2027-02-18。

## 环境变量模板

见各目录的 `.env.example`。真实值只填在服务器后台，绝不进仓库、绝不发聊天。
