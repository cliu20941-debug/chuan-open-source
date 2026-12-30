# QQ 30 秒巡查中继

NapCat HTTP 客户端 → 这里 → 巡查脚本轮询 `/status`。

- 只返回一个计数，不存消息内容，不存 QQ 号。
- 环境变量见 `.env.example`（真实值只填在 Railway 后台）。

部署：Railway 项目 `diligent-elegance`（新加坡），`node server.js`。
