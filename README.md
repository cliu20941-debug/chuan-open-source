# 川的服务器与源代码开源

川的个人网站、后端、转发服务和 QQ 中继的代码与部署参数，全部开源在这里。

> ⚠️ **安全声明**：这个仓库里没有任何密码、密钥、授权码、Token、Master Key。所有真正的秘密都只存在服务器的环境变量里，这里只有代码和参数模板（占位符）。不要把真实的秘密提交进来。

## 仓库结构

| 目录 | 内容 |
| --- | --- |
| `cloud-code/` | 个人网站的 Back4app 云函数：注册验证码、文案收藏、注册用户列表 |
| `parse-proxy/` | Railway 转发服务：把网站请求转发到 Back4app（因为手机直连 parseapi.back4app.com 打不开） |
| `qq-relay/` | QQ 30 秒巡查中继：NapCat → 这里 → 巡查脚本轮询状态 |
| `qq-patrol/` | QQ 私聊巡查 (GitHub Actions 版)：每 5 分钟查川的新私聊，先回一句“收到啦”顶住并记进 `state.json` 排队，等小小瑶的巡查正式回；工作流在 `.github/workflows/qq-patrol.yml` |
| `servers.md` | 全部服务器清单：服务、地区、套餐、有效期、部署方式 |
| `website/` | 个人网站前端在另一个仓库：[chuan-homepage](https://github.com/cliu20941-debug/chuan-homepage) |

## 快速开始

1. 复制各目录下的 `.env.example` 为 `.env`，按里面的说明填真实值（只填在服务器上，不要提交）。
2. Back4app 云函数：见 `cloud-code/README.md`。
3. Railway 服务：见 `parse-proxy/README.md` 与 `qq-relay/README.md`。

## 许可证

MIT License，见 `LICENSE`。
