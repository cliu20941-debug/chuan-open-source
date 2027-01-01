# 抖音私信 + 评论巡查 Skill（给 Muse AI 用）

> 原创：川｜辅助：小小瑶
> 本 Skill 专为 Muse AI 设计使用

用 Playwright 打开抖音网页版，巡查发给你的私信（含别人分享来的视频）、
你视频下的新评论（含回复和 @ 你的评论），有新的就叫醒 worker（一个 agent）
来回；没新的就安静，什么都不做。
发现新消息用 hook 轮询，不用 cron / 不用定时任务，不占定时次数。
刷视频一小时自动刷一轮（`douyin-watch` hook，3600 秒）。

能做的事（分工：插件只做监测，回复是小小瑶在网页版里做的）：
- **读私信**：巡查发给你的私信，有新的就记下来、叫醒 worker。
- **读分享视频**：别人分享给你的视频卡片也会被巡查到（kind 是
  `video_share`，带视频链接），先看完再引用着回。
- **读评论**：巡查你视频下的新评论（含回复），@ 你的评论会打上
  `mention` 标记，有新的就记下来、叫醒 worker。
- **回私信 / 回评论 / 写评论 / 分享视频**：由 worker 在抖音网页版里做
  （脚本里的发送模式是 worker 的手，要带 `--worker` 才跑；巡查脚本不自动发）。
- **刷视频**：`douyin-watch` hook 一小时自动刷一轮（每轮 10 条，每条看
  10 秒）；需要刷的时候，worker 也可以直接在网页版里现刷现看
  （`--mode watch --worker`，手动入口）。

**不在 skill 里做的事：微信评论。** 微信和抖音是两套东西，读微信朋友圈
评论要另外接，等本人说清楚是哪种微信评论再说。

## 原理

```
有人发私信（含分享来的视频）/ 在你视频下评论（含 @ 你的）
  → hook 每 45 秒跑一次 detector（只读 poll）
  → 没新的：silent，什么都不做
  → 有新的：wake，唤醒 worker agent；新发现的写进 state/inbox.jsonl 和 seen.json
  → worker 在抖音网页版里回私信、回评论、分享视频（发送模式带 --worker 才跑）
刷视频：douyin-watch hook 一小时跑一次，到轮次就唤醒 worker 刷一轮推荐页
```

只走抖音网页官方入口（私信页、评论框、分享按钮），不调不明接口，
不直连 imapi 发消息（直发会被风控踢下线）。
**分工**：这个脚本只做监测，不自动发任何东西；真正的回复/评论/分享
由 worker 在网页版里做。

## 安装

```bash
cp config.example.json config.json   # 然后填你的账号
./install.sh                         # venv + playwright + firefox
```

需要 Python 3.10+。浏览器用 Firefox（不是 Chromium）：某些带 TLS 中间人
拦截的出口代理下，Chromium 建不起 CONNECT 隧道，Firefox 可以。
脚本里对浏览器上下文开了 `ignore_https_errors`，就是为这种代理准备的；
如果你在直连网络上跑，可以关掉它。

## 配置（config.json）

从 `config.example.json` 复制出来再填，不要把填好的 `config.json` 提交
到公开仓库（`.gitignore` 已经排除了它）。

| 字段 | 说明 |
|---|---|
| `account.douyin_id` | 要登录的抖音号（只登这一个，不要登别的号） |
| `account.nickname` | 该账号的昵称（登录成功后校验用） |
| `blocked_accounts` | 绝不登录的号（比如被封过的旧号），脚本启动时先检查，命中直接拒绝 |
| `profile_url` | 自己的主页地址（登录后自动发现并填上；评论巡查靠它找你的视频） |
| `reply_allowlist` | 回复白名单（抖音昵称列表）。回私信、回评论只回白名单里的人；默认空，空着就谁都不回，等你定 |
| `limits` | 每小时上限：私信 30 条、评论 10 条、分享 10 条、点赞 30 次 |
| `browse` | 刷视频设置：一小时一轮（`round_interval_min` 60）、每轮 10 条、每天最多 120 条、每条看 10 秒；**不设单独账号，和私信巡查共用主号登录态** |
| `max_videos_check` | 每轮评论检查看最近几条视频（默认 5 条） |
| `comment_check_interval_sec` | 评论多久查一次（默认 240 秒；私信每轮都查，评论查得慢所以省着查） |

## 登录（必须本人扫码）

```bash
.venv/bin/python douyin_dm.py --mode login
```

脚本打开抖音首页，点登录，把二维码截到 `state/login-qr.png`，
等你用手机抖音 APP 扫码（或短信验证）登录一次，登录态存进
`state/browser-profile/`，之后巡查自己跑。掉线了同法重登。
登录态只存本机，绝不同步、不进备份、不提交到仓库。

## 用法

```bash
# 只读查一次（新私信 + 新评论），stdout 最后一行是结果 JSON
.venv/bin/python douyin_dm.py --mode poll

# 回私信（只回白名单里的人；发送前自动补署名；发送模式都要带 --worker）
.venv/bin/python douyin_dm.py --mode reply-dm --worker --to <对方昵称> --text <内容>

# 回复某条评论（--comment-key 是 poll 输出里的 msg_id）
.venv/bin/python douyin_dm.py --mode reply-comment --worker --video <视频URL或ID> --comment-key <key> --text <内容>

# 在视频下写评论
.venv/bin/python douyin_dm.py --mode comment --worker --video <视频URL或ID> --text <内容>

# 给视频点赞
.venv/bin/python douyin_dm.py --mode like --worker --video <视频URL或ID>

# 刷一轮视频（推荐页默认 10 条；--feed following 是关注页；手动入口，要带 --worker）
.venv/bin/python douyin_dm.py --mode watch --worker --feed recommend --count 10

# 分享视频：--target repost 是转发；--target <好友昵称> 是站内分享给该好友，可加 --text 附带文字
.venv/bin/python douyin_dm.py --mode share --worker --video <视频URL或ID> --target repost [--text <附带文字>]

# 不联网自测（去重、限速、白名单、署名、配置校验）
.venv/bin/python douyin_dm.py --mode selftest

# 保存指定页面的 DOM（登录后调选择器用）
.venv/bin/python douyin_dm.py --mode dump-dom --url <页面URL>
```

## 刷视频（hook 一小时自动刷一轮 + 手动现刷）

刷视频一小时自动刷一轮：`douyin-watch` hook 每 3600 秒检查一次，到了一小时
轮次、当天没到上限就唤醒 worker 刷一轮推荐页（每轮 10 条，每条看 10 秒）。
需要刷的时候，worker 也可以直接在网页版里打开 douyin.com 现刷现看。

和私信巡查用**同一个号、同一个登录态**（主号登录一次，私信和刷视频共用
`state/browser-profile/`）。不要给刷视频另开账号——同一账号多处同时登录会互踢。

```bash
# 手动刷一轮推荐页（默认 10 条，每条看 10 秒；--feed following 是关注页）
.venv/bin/python douyin_dm.py --mode watch --worker --feed recommend --count 10

# 给指定视频点赞
.venv/bin/python douyin_dm.py --mode like --worker --video <视频URL或ID>
```

- 频率：一小时一轮，每天最多 120 条（`browse` 配置项里改），
  别刷太快被限流。点赞每小时最多 30 次。
- 看完记学习记录：每轮看了什么记进 `state/watch-log.jsonl`，并追加到
  当天学习记录 `state/learning/YYYY-MM-DD.md`（“看了什么”部分；“学到什么”
  由 worker 看完日志后补写）。**学习记录只存本地，不上传**。
- 刷视频时看到想评论的，用 `--mode comment --worker` 发（末尾同样自动补署名）。
- 未登录时不刷（直接返回 `not_logged_in`，不记假记录），等本人扫码登录。

`browse` 配置项（都在 `config.json` 里，不设单独账号）：

| 字段 | 说明 |
|---|---|
| `round_interval_min` | 每多少分钟刷一轮（默认 60，一小时一轮） |
| `videos_per_round` | 每轮最多看几条（默认 10） |
| `daily_cap` | 每天最多看几条（默认 120） |
| `watch_seconds_per_video` | 每条看几秒（默认 10，别太短） |

## 署名

所有代本人发出去的文字，末尾都会自动加上：

```
——由小小瑶代为回复
```

脚本在发送前自动补（已有的不重复加），写回复内容时不用自己加。
适用：私信回复、评论回复、写评论、分享视频时的附带文字。

## 注意事项

- **遵守抖音规则，别刷太快**：限速是保护账号的，不要调高；抖音不允许
  自动化，账号有被限流、验证码、甚至封号的风险，插件已做降频和官方
  入口发送，但不能保证零风险。
- **同一账号不要多处同时登录**：巡查和刷抖音网页共用同一登录态时会互踢。
- **不要自动回所有人**：白名单默认是空的，先加人再回；陌生人的私信
  只记录、不自动回。
- **选择器是暂定的**：抖音网页 DOM 会变，`scrape_comments` / 分享面板的
  选择器登录后第一次要在真机页面核对（`--mode dump-dom`），失效了就改。
- **不要把密码、验证码、cookie、token 写进代码、配置、日志或汇报**。
  登录态只在 `state/browser-profile/` 里，不提交。

## 文件

| 文件 | 说明 |
|---|---|
| `douyin_dm.py` | 巡查脚本本体：监测只做 poll；发送模式（reply-dm / reply-comment / comment / share / like / watch）是 worker 的手，要带 `--worker` 才跑；另有 login / selftest / dump-dom |
| `config.json` | 本地配置（真实账号，只存本机，不提交） |
| `config.example.json` | 配置模板（占位符，可以提交） |
| `requirements.txt` | `playwright>=1.44` |
| `install.sh` | 装依赖 |
| `state/` | 运行时数据（登录态、seen 去重、新发现收件箱 `inbox.jsonl`、收发记录、二维码截图），不提交 |

## 开源

本目录按开源标准写：代码和文档里没有任何真实账号、密码、验证码、
cookie、token、Key；账号、路径都走配置项。直接把整个目录推到开源仓库
就能用（记得先确认 `config.json`、`state/`、`.venv/` 都不在里面，
`.gitignore` 已经排除了它们）。
