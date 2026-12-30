# Parse 转发服务（Railway）

川的手机打不开 `parseapi.back4app.com`，所以网站前端不直连 Back4app，改走这个转发服务。

- 只转发到 `https://parseapi.back4app.com`，不是开放代理。
- 不记录、不保存 session token、密码、验证码。
- CORS 只允许 `https://cliu20941-debug.github.io`。
- `/` 返回 `{"ok":true}`。

部署：Railway 项目 `diligent-elegance`（新加坡），来源 GitHub 仓库 `chuan-homepage` 里的 `parse-proxy/`，启动命令 `node server.js`。公开域名示例：`https://chuan-parse-proxy-production.up.railway.app/`。

Railway Trial 约 2027-01-27 到期；长期免费方案是等 `liuhongchuan.eu.org` 批下来后绑 Cloudflare 自定义域名做转发。
