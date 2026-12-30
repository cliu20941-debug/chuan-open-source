# Back4app 云函数（chuan-homepage 应用）

## 文件

| 文件 | 说明 |
| --- | --- |
| `register.js` | 注册验证码：`sendRegisterCode`、`verifyRegisterCode`（QQ 邮箱 SMTP 发 6 位码，10 分钟有效，60 秒重发间隔） |
| `fav.js` | 文案收藏与后台列表：`saveWenanFav`、`listMyFavs`、`listUsers`（仅 Admin）、`listFavsAdmin` |
| `main-combined.js` | 单文件合版草稿：访客记录 `logVisit`、管理员探活 `adminPing`、清理 `cleanupVisitors` + 上面全部功能。已通过 `node --check`，部署时建议走拆分文件 |

## 线上部署方式（已验证）

线上 `cloud/main.js` 只有两行 `require`：

```js
require('./register.js');
require('./fav.js');
```

再加上原来 118 行的访客/管理员/清理代码。部署时上传新文件，不删除旧文件（Back4app 网页编辑器不允许删除 `main.js` 这个必需文件）。

## 环境变量（Back4app → App Settings → Environment Variables）

见 `.env.example`。其中 `SMTP_PASS` 填 QQ 邮箱的**授权码**，不是 QQ 登录密码。

## 注意

- 验证码只存哈希（HMAC-SHA-256），日志里绝不打印验证码。
- `RegisterCode`、`WenanFav` 类的客户端读写权限全部关闭，只能由云函数用 masterKey 操作。
