# 抖音私信 + 评论巡查 Skill — 给 Muse AI 用

> 原创：川｜辅助：小小瑶
> 本 Skill 专为 Muse AI 设计使用

巡查发给你的抖音主号的私信（含别人分享来的视频）、你视频下的新评论
（含回复和 @ 你的评论）；有新的就唤醒 worker 回，没新的就安静。
**不用 cron，不占任何定时次数。** 刷视频一小时自动刷一轮
（`douyin-watch` hook，3600 秒）。

账号只认 `~/workspace/douyin-dm/config.json` 里 `account.douyin_id` 指定的
那一个号（自己的主号）。不要登别的号；`blocked_accounts` 里的号（比如被封
过的旧号）脚本启动时直接拒绝。本 skill 和代码里不写任何真实账号、密码、
验证码、cookie、token、Key——账号、路径都走配置项。

## 分工（本人定的，核心）

**插件只做监测，回复是小小瑶在网页版里做的。**

```
有人发私信 / 在你视频下评论
  → hook douyin-dm-patrol 每 45 秒跑一次 detector（只读 poll，30~60 秒区间，取中间值）
  → 没新的：silent，什么都不做
  → 有新的：wake，唤醒 worker agent；新发现的写进 state/inbox.jsonl 和 seen.json
  → worker（小小瑶）被叫醒后，打开抖音网页版，在网页里回私信、回评论、分享视频
  → 发送动作由 worker 显式发起（脚本里的发送模式要带 --worker 才跑），巡查脚本不自动发
```

- 监测是插件的活：poll 私信（含别人分享来的视频卡片）、poll 评论（含
  自己视频下的新评论、回复和 @ 我的评论），发现新的就记下来、叫醒 worker。
- 回是小小瑶在云电脑的网页版里做的：worker 被叫醒后打开 douyin.com，
  在网页里回私信、回评论、分享视频。不是插件脚本自己自动发。
- 脚本里的发送模式（reply-dm / reply-comment / comment / share / like /
  watch）是 worker 的手：只接受 worker 显式带 `--worker` 发起，没有
  `--worker` 就拒绝（`worker_only`）。hook 的 detector 只调 `--mode poll`，
  永远不会触发发送。
- 刷视频是 `douyin-watch` hook 的活：一小时自动刷一轮（3600 秒，
  见“刷视频”一节）；需要刷的时候 worker 也可以手动在网页版里现刷现看。

**不在 skill 里做的事：微信评论。** 本人提过微信评论，但微信和抖音是两套
东西，读微信朋友圈评论要另外接；而且之前同步里有“本人决定不用微信了”的
说法，还没跟本人确认。等本人说清楚是哪种微信评论（朋友圈评论？公众号
评论？微信里的什么）再说，**先别把微信写进 skill**。

为什么是 hook 不是 cron / systemd 常驻：
- 巡查本质是“定时查一次”，hook 就是为这种“轻量轮询、有情况才唤醒”设计的；不用 cron 就不占一天 200 次的定时上限。
- 回复要判断内容、要看评论上下文，都得靠 agent；systemd 服务自己发不起 agent 回复，还得另想办法唤醒，等于多绕一圈。
- 恢复也简单：hook 由运行时管理（dry_run / enable / disable / logs），状态在 `~/hooks/state/`。

为什么浏览器用 Firefox 不用 Chromium：
- 这台 VM 的出口代理会做 TLS 中间人拦截，Chromium 连 CONNECT 隧道都建不起来
  （ERR_TUNNEL_CONNECTION_FAILED，换 IPv4、清环境变量、换完整版 Chromium 都一样），
  而 Firefox 加 `ignore_https_errors` 后能正常打开抖音网页。
  `ignore_https_errors` 只影响浏览器对证书的校验，不影响登录态本身。

## 关键文件

| 文件 | 干嘛的 |
|---|---|
| `~/workspace/douyin-dm/douyin_dm.py` | 巡查脚本本体：监测只做 poll（hook 调这个）；发送模式（reply-dm / reply-comment / comment / share / like / watch）是 worker 的手，要带 `--worker` 才跑；另有 login / selftest / dump-dom。一次性命令，跑完就退出 |
| `~/workspace/douyin-dm/config.json` | 本地配置：登录号、白名单、限速、主页地址；**只存本机，不提交、不进记忆包** |
| `~/workspace/douyin-dm/config.example.json` | 配置模板（占位符，可以公开） |
| `~/workspace/douyin-dm/README.md` | 开源说明：装、配、登录、注意事项 |
| `~/workspace/douyin-dm/.gitignore` | 排除 `state/`、`.venv/`、日志、`config.json` |
| `~/workspace/douyin-dm/state/` | 运行时数据：登录态 `browser-profile/`、去重 `seen.json`、新发现收件箱 `inbox.jsonl`、收发记录、二维码截图、刷视频记录 `watch-log.jsonl`、学习记录 `learning/`、浏览器锁 `.browser-lock`；不提交 |
| `~/workspace/douyin-dm/douyin_dm.log` | 巡查日志 |
| `~/hooks/scripts/douyin-dm-patrol.sh` | hook 的 detector 脚本（hook 定义里存的正式版） |
| `~/hooks/definitions/douyin-dm-patrol.json` | hook 定义：id、轮询间隔 45 秒、超时 600 秒、worker 指令 |
| `~/hooks/scripts/douyin-watch.sh` | 刷视频 hook 的 detector 脚本——**已启用**（本人 2027-01-02 定：刷视频一小时自动刷一轮，3600 秒；见“刷视频”一节） |
| `~/hooks/definitions/douyin-watch.json` | hook 定义：id、轮询间隔 3600 秒（一小时一轮）、worker 指令——**已启用** |
| `~/hooks/state/` 下的 `woken.json`、`consec_failures` | hook 自己的状态：最近唤醒过的 msg_id（15 分钟内不重复唤醒）、连续 poll 失败次数 |
| `~/hooks/logs/douyin-dm-patrol.jsonl` | hook 每次轮询的记录（silent / wake、原因、耗时） |

## 登录（必须本人扫码）

```bash
cd ~/workspace/douyin-dm
.venv/bin/python douyin_dm.py --mode login
```

脚本打开抖音首页，点登录，把二维码截到 `state/login-qr.png`，等你用手机
抖音 APP 扫码（或短信验证）登录一次（最多等 240 秒），登录态存进
`state/browser-profile/`。成功后脚本顺便找你的主页地址存进
`config.profile_url`（评论巡查靠它找你的视频）。掉线了同法重登。
**同一账号不要多处同时登录**——巡查和刷抖音网页共用同一登录态时会互踢。

## Detector 怎么判断（`~/hooks/scripts/douyin-dm-patrol.sh`）

1. 跑一次 `.venv/bin/python douyin_dm.py --mode poll`（只读，不发消息）。
   poll 输出 stdout 最后一行是结果 JSON：
   `{"new": true/false, "reason": "...", "messages": [...], "comments": [...]}`。
   `messages` 里有两种：`kind: "dm"`（文字私信）和 `kind: "video_share"`
   （别人分享来的视频卡片，带 `video_url`，没文字时文本是 `[视频]`）；
   `comments` 里每条有 `mention` 标记（评论里有没有 @ 我）。
   私信每轮都查；评论查得慢，每 240 秒才查一次（`state/last_comment_check` 记时间）。
2. poll 失败（exit 1 浏览器/网络、exit 2 缺 playwright、exit 4 账号被拦截）：
   记连续失败次数，silent；连续失败满 6 次才 wake 一次报警，并把计数清零，避免每轮都报警。
   `not_logged_in` 不算失败（等本人扫码就行），也 silent，不报警。
3. `new: false` → silent。原因一般是 `no_new_dm` / `no_new_comment` /
   `not_logged_in`（等扫码）/ `profile_not_configured`（主页地址还没配，
   登录成功后自动发现，配不上就手动填 `config.profile_url`）。
4. `new: true` → 取每条新消息的 `msg_id`（派生 key，见下）、发件人、文本
   （截 500 字）、时间、视频地址。查 `woken.json`：15 分钟内已为同一条
   唤醒过 → silent（等 worker 处理）；否则记下这次唤醒，wake，payload
   带上私信列表和评论列表。
5. dry run 时不写任何真实状态（`HATCH_HOOK_DRY_RUN=1` 时跳过 `woken.json`
   和失败计数的写入），所以 dry run 不会污染下一次真实轮询。

## Worker 被唤醒后怎么做（hook 定义里的 prompt）

1. 先重跑一次 `--mode poll` 确认（以这次为准；显示没有新消息就不用回，直接汇报）。
   也可以读 `state/inbox.jsonl` 看新发现的都记了什么。
2. 回私信：只回 `config.reply_allowlist` 白名单里的人。白名单默认是空的，
   空着就谁都不回——先让本人定白名单再回。
   worker 在网页版里回：`douyin_dm.py --mode reply-dm --worker --to <对方昵称> --text "<回复>"`。
   回复以脚本输出 `{"ok": true}` 为准；ok false 一律按失败处理，不要说发了。
   **注意**：发送模式都要带 `--worker`（没有就拒绝），这是分工的铁律——
   回是 worker 在网页版里做的，不是巡查脚本自动发的。
3. 回评论 / 写评论 / 分享：见下节“评论与分享”（同样带 `--worker`）。
4. 用本人的口吻回（呆萌可爱、短句自然、带颜文字，先安慰再说事）。
   **不要自己加署名**——脚本发送前会自动补（见铁律）。
5. 在执行摘要里汇报：回了哪条、怎么回的（私信/评论/分享）、ok 与否；
   如果没回，说原因（不在白名单、限速、找不到会话等）。
6. 不要重复回同一条（去重走 `seen.json` + hook 的 `woken.json` 双重）。

## 评论与分享

和私信一样：走抖音网页官方入口，不调不明接口；内容由 worker 定，
脚本只负责发现新评论；**发送由 worker 在网页版里做**（命令都要带
`--worker`，没有就拒绝）。去重同样做；限速要注意，别刷太快被限流。

### 发现新评论

- poll 每 240 秒查一次：打开 `config.profile_url`（自己的主页），取最近
  `max_videos_check`（默认 5）条视频，逐个打开视频页抓评论（作者、文本、时间）。
  抓到的包括顶层评论和别人回复的评论（`reply-item` 选择器）。
- 评论里 @ 了我的（`@昵称` 或 `@抖音号`），会打上 `mention: true`，
  唤醒数据里能一眼看到。注意：只查自己视频下的评论；别人视频下 @ 我的
  （要查通知中心）目前不覆盖，poll 里不报。
- 新评论以派生 key（`cm:` + sha256(作者+视频ID+文本+时间)[:16]）不在
  `seen.json` 里为准，输出进 poll 结果的 `comments` 里。
- 评论选择器是暂定的：抖音网页 DOM 会变，登录后第一次要在真机页面核对
  （`--mode dump-dom --url <视频页地址>` 看实际结构），失效了就改选择器。

### 回评论

```
.venv/bin/python douyin_dm.py --mode reply-comment --worker --video <视频URL或ID> --comment-key <poll 输出里的 msg_id> --text "<回复>"
```

脚本重新打开视频页，按 key 找到那条评论，点它的“回复”按钮，在官方
回复框里发出去。只回白名单里的人（和私信一样）。找不到那条评论、
找不到回复按钮、对方不在白名单时都拒绝并说明原因。

### 写评论

```
.venv/bin/python douyin_dm.py --mode comment --worker --video <视频URL或ID> --text "<评论>"
```

在视频页的官方评论框里发表一条新评论。由 worker 按本人指示发起，
不走白名单，但同样限速（每小时 10 条）。

### 分享视频

```
.venv/bin/python douyin_dm.py --mode share --worker --video <视频URL或ID> --target repost [--text <附带文字>]
.venv/bin/python douyin_dm.py --mode share --worker --video <视频URL或ID> --target <好友昵称> [--text <附带文字>]
```

- `--target repost`：点分享面板里的“转发”，转发到自己的动态。
  有附带文字时，若面板里有配文框就填进去，没有就只完成转发并如实注明文字没附上。
- `--target <好友昵称>`：站内分享给该好友；有附带文字时，分享成功后把
  附带文字当作私信发给该好友（本人主动发起的分享，不走回复白名单）。
- 分享限速每小时 10 次。
- **按抖音 ID 找好友**：本人给的是数字抖音 ID（如 `<好友抖音号>`），脚本
  要的是好友昵称。找法：先打开私信列表（`--mode poll` 的输出里有发件人
  昵称），按昵称匹配；或打开该 ID 的主页（`https://www.douyin.com/user/<ID>`）
  看昵称，再用昵称分享。**按 ID 实在找不到会话，就如实报哪个没找到、
  为什么，不要猜一个昵称发出去。**

### 分享规则（川亲口定的）

- **每轮分享数（2027-01-02 02:43、02:44 定）**：每刷完一轮视频，分别
  分享——<好友甲> 2 个、<好友乙> 2 个、<好友丙> 1 个。<好友丙>是抖音上的一个好友（抖音号 `<好友抖音号>`）。**顺序：<好友甲>先，<好友乙>后**；<好友丙>的那 1 个
  同轮一起分享。注意：`<好友抖音号>` 在 `blocked_accounts` 里，但那只是
  拦**登录号**，不拦分享给她——这次是本人亲口让分享的，按她的话为准。
- **只分享真想分享的（2027-01-02 02:41、02:43 定）**：觉得好笑、好看、
  适合对方、看到就想起对方的那种才分享；没感觉的别分享，别见一个分享
  一个，少分享没关系，**别机械分享**。
- **每个分享都要附一句为什么分享（2027-01-02 02:40 定）**：理由要贴视频
  内容（比如“这个太好笑了，你肯定喜欢”），不能只发个视频不说话。末尾
  署名“——由小小瑶代为回复”由脚本自动补。
- **内容偏好（2027-01-02 02:45 定）**：不用刻意去搜，正常刷推荐页、
  刷到这类就分享——给<好友乙>分享**王者荣耀**相关的视频；给<好友甲>分享
  关于**歌**的、关于**周杰伦**的、关于**风景**的、关于**宠物**的视频；
  <好友丙>那 1 个不分内容，刷到想分享的就行。
- **分享给<好友丙>的时候可以顺便和她聊两句**（2027-01-02 02:44 定）。
- **回别人分享来的视频（2027-01-02 02:40 定）**：先把视频看完，再
  **引用着那条视频回**（点视频消息上的引用/回复功能），不是单独发一条文字。
- 分享限速每小时 10 次——每轮一共才 5 个（2+2+1），在限速内，不用担心超。

### 去重与限速

- 去重：`seen.json` 记所有已发现的新私信/新评论的派生 key（最多 2000 条），
  已回过的不重复处理；hook 的 `woken.json` 再挡一层（15 分钟内同一条不重复唤醒）。
- 限速（每小时，写在 `state/sent.jsonl` 里计数）：私信 30 条、评论 10 条、
  分享 10 条、点赞 30 次。超了脚本直接拒绝，不硬发。不要调高——限速是保护账号的。

## 刷视频（hook 一小时自动刷一轮 + 手动现刷）

**本人定的频率（2027-01-02 02:38）：刷视频一小时一次。** `douyin-watch`
hook 每 3600 秒检查一次，到了一小时轮次、当天没到上限就唤醒 worker 刷一轮
推荐页（每轮 10 条，每条看 10 秒，每天最多 120 条）。
巡查（私信/评论/分享视频）是另一路 hook，每 45 秒跑一次，两边不冲突。

和私信巡查用**同一个号、同一个登录态**（主号登录一次，私信和刷视频共用
`state/browser-profile/`）。不要给刷视频另开账号——同一账号多处同时登录
会互踢。别人在别的服务器上用的号和这边不同，不冲突。

- 自动入口：`douyin-watch` hook 到轮次就 wake worker，worker 按 hook 指令
  跑 `--mode watch --worker --feed recommend --count 10`（关注页用
  `--feed following`），一条一条往下看，记下看了什么（标题、作者、链接）。
  抓视频信息读的是视频卡片节点：卡片 `.discover-video-card-item[data-aweme-id]`，
  标题是卡片内 `span[data-feed-ad-click-refer="title"]`（兜底读封面图 alt），
  作者是 `span[data-feed-ad-click-refer="name"]`，链接由 `data-aweme-id` 拼
  `https://www.douyin.com/video/<id>`。别再读 `document.body` 前几行文字——
  那是页面导航（精选/推荐/关注……），不是视频信息（2027-01-02 02:42/02:43 两轮
  就是这么抓空的）。开刷前先等第一张卡片渲染出来（最多 30 秒），一张没有就
  报错返回、不记假记录；没有 video_id 的卡片不记。验证：2027-01-02 02:57 免登录
  实刷 10 条，10/10 有真实标题、作者、视频 ID，`--mode selftest` 通过。
- 每轮刷完的分享：见“分享规则”一节——<好友甲> 2 个、<好友乙> 2 个、<好友丙> 1 个，
  只分享刷到真想分享的，每个分享附一句为什么。
  未登录时不刷（直接返回 `not_logged_in`，不记假记录）。
  不登录也能测推荐页能不能打开：`--mode watch --worker --anon --count 3`
  （只测打开和翻页，记录标 anon，不记轮次、不进学习文件）。
- 手动入口：需要刷的时候 worker 也可以直接在网页版里现刷现看，命令一样。
- 点赞：`--mode like --worker --video <视频URL>`，走网页点赞按钮，每小时最多 30 次。
  看到想评论的用 `--mode comment --worker` 发（末尾同样自动补署名）。
- 学习报告：每轮看了什么记进 `state/watch-log.jsonl`，并追加到当天学习
  记录 `state/learning/YYYY-MM-DD.md`（“看了什么”部分）；worker 看完日志后
  把“学到什么”补写进同一文件。**学习记录只存本地，不上传**。
- 频率：`browse` 配置项（`round_interval_min` 60 分钟、**一小时一轮**、
  `videos_per_round` 10 条、`daily_cap` 每天 120 条、
  `watch_seconds_per_video` 10 秒），别刷太快被限流。
- 私信巡查（45 秒一轮）和刷视频（一小时一轮）共用同一个 Firefox profile，
  脚本里有浏览器锁（`state/.browser-lock`）串行化：拿不到锁的等一会儿，
  等不到就报 `browser_busy`，poll 当作 silent 下次再查，不硬抢。

## 手动操作

```bash
# 看 hook 是不是在跑、最近几次判了什么
hooks.logs  # 工具：hooks.logs(id="douyin-dm-patrol", limit=10)

# 只测脚本，不唤醒 agent、不写真实状态
hooks.dry_run  # 工具：hooks.dry_run(id="douyin-dm-patrol")

# 真跑一次（会写真实状态；无新消息时就是一次 silent）
hooks.run  # 工具：hooks.run(id="douyin-dm-patrol")

# 停用 / 启用
hooks.disable  # 工具：hooks.disable(id="douyin-dm-patrol")
hooks.enable   # 工具：hooks.enable(id="douyin-dm-patrol")

# 手动查一次（只读，不唤醒）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode poll

# 不联网自测（去重 key、限速、白名单、署名、配置校验）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode selftest

# 保存指定页面的 DOM（调选择器用）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode dump-dom --url <页面URL>

# 扫码登录（需本人扫码）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode login

# 刷一轮视频（推荐页 10 条；--feed following 是关注页；worker 手动入口，要带 --worker）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode watch --worker --feed recommend --count 10

# 给视频点赞（worker 手动，要带 --worker）
cd ~/workspace/douyin-dm && .venv/bin/python douyin_dm.py --mode like --worker --video <视频URL>

# 刷视频 hook（一小时一轮）——已启用（本人 2027-01-02 定：刷视频一小时一次）
hooks.enable  # 工具：hooks.enable(id="douyin-watch")（已启用）
hooks.logs  # 工具：hooks.logs(id="douyin-watch", limit=10)
```

## 出问题怎么查

- Hook 最近判了什么：`hooks.logs(id="douyin-dm-patrol")`，看 outcome（silent/wake）和 reason。
- 巡查本身的日志：`~/workspace/douyin-dm/douyin_dm.log`。
- poll 一直失败：看失败次数是否到 6 次触发了报警 wake；常见原因是
  浏览器打不开抖音（代理/网络）、Firefox 没装好、登录失效（`not_logged_in`
  不算失败，等本人扫码）。
- 怀疑 detector 脚本坏了：先 `hooks.dry_run` 看 decision 和 reason，再对着
  `~/hooks/scripts/douyin-dm-patrol.sh` 改，改完再 dry run，通了再 enable。
- 评论抓不到 / 分享按钮找不到：先 `--mode dump-dom --url <视频页地址>` 看
  实际 DOM，再改 `scrape_comments` / `share_video` 里的选择器。
- 消息回了但对方说没收到：查 `state/sent.jsonl` 里那条的 `ok` 和时间戳，
  再看 `douyin_dm.log` 里对应的发送记录。

## 铁律

- **分工（本人定的）**：插件只做监测（poll 新私信、新评论，写进
  inbox/seen，wake worker）；回复/评论/分享/刷视频由小小瑶在网页版里做，
  脚本不自动发。发送模式都要带 `--worker`，没有就拒绝。
- **署名（本人定的）**：凡是代本人发出去的东西，文字末尾都要加上
  “——由小小瑶代为回复”。适用：回私信、分享视频时的附带文字、回评论、
  写评论。**脚本在发送前自动补（已有的不重复加），worker 写内容时不要
  自己加署名**，否则会重复。
- **分享规则（本人定的）**：每轮<好友甲> 2 个、<好友乙> 2 个、<好友丙> 1 个；只分享
  刷到真想分享的，别机械分享；每个分享附一句为什么；回别人分享来的视频
  要引用着视频回。详见“分享规则”一节。
- **不要再给巡查新建 cron**：这就是 hook 版的意义，定时次数要留给每小时全量备份。
- **只登配置里的那一个号**：不要登别的号；`blocked_accounts` 里的号
  （比如被封过的旧号）脚本启动时直接拒绝。**刷视频和私信巡查共用
  主号登录态，不要给刷视频另开账号**，同一账号多处同时登录会互踢；
  别人在别的服务器上用的号和这边不同，不冲突。
- **不要把密码、验证码、cookie、token、Key 写进代码、配置、日志、汇报
  或任何新文件**。登录态只在 `state/browser-profile/` 里，不提交、不进记忆包。
- **不要调不明接口发消息**：所有发送都走抖音网页官方输入框/按钮。
- 回复以脚本输出 `{"ok": true}` 为准，没有 ok 的发送回执一律按失败处理。
- **不要自动回所有人**：白名单默认空，先加人再回；陌生人的私信只记录、不自动回。
