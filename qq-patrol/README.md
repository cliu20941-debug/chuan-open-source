# QQ 私聊巡查 (GitHub Actions 版)

川发私聊给 QQ 小号 (1847754559, 泪难誓真心) 后, 这个工具先回一句固定的"收到啦"顶住,
并把消息记进 `state.json` 排队, 等小小瑶那边的巡查来正式回。
它跑在 GitHub Actions 上, 不占小小瑶系统里每天 200 次的定时额度。

> ⚠️ **先说清楚 5 秒那件事**: 川记得小瑶瑶以前有个 5 秒巡查。瑶 2026-12-31 查了小瑶瑶的记录:
> 小瑶瑶实际跑的是**每 10 分钟**巡查; 5 秒盯守没核实、还在修, 没有代码配置可抄;
> 交接清单写的每 1 分钟是川确认的**目标频率**, 不是实际跑通的频率。
> 所以这个工具不按"5 秒跑通了"来重做, 下面写的延迟都是按文档和实测算的, 不编。

## 架构: 为什么是这样

| 方案 | 结论 |
|---|---|
| Muse 系统定时 | 每天最多 200 次, 现有任务已占 50 次, 1 分钟要 1440 次排不下; 10 分钟是当时最快速度。现在这套仍在跑正式回复, 见"分工"。 |
| GitHub Actions 定时轮询 (本工具一期) | **已采用。** GitHub 文档原话: "The shortest interval you can run scheduled workflows is once every 5 minutes." `* * * * *` 写了也不会按 1 分钟跑, 高峰期还可能延迟、丢队。公开仓库的标准 Runner 免费且不限分钟 (GitHub 文档: "free and unlimited on public repositories"), 不用绑卡不用付费。 |
| 多个工作流错峰拼 1 分钟 | **不做。** 绕 5 分钟下限的偏方, 跑起来不可靠还会被限流, 不值得。 |
| NapCat 事件推送触发 (二期) | **真正的实时路, 按瑶的建议留好了口子。** QQ 本体一直在 Railway 新加坡 NapCat, OneBot HTTP 和 WebSocket 已启用, 消息事件本来就实时推给 qq-relay (见 `../qq-relay/`), 只是中继现在只计数不触发。见下面"二期: 事件触发"。 |

## 真实延迟 (别编, 按文档和实测算)

- **"收到啦"**: 定时每 5 分钟一轮 + Runner 启动约 30–60 秒, 所以川发消息后通常 3–6 分钟收到"收到啦", 最坏约 6 分钟 (再加 GitHub 高峰期延迟)。
- **正式回复**: 仍走小小瑶本地每 10 分钟的巡查读 `state.json` 排队来回, 通常在"收到啦"之后 5–10 分钟, 最坏约 16 分钟。
- **一期没有让正式回复变快**, 变快的是"你发了就有人应一声", 以及巡查不再占 Muse 的定时额度。想让"收到啦"也进 1 分钟内, 走二期事件触发。

## 分工与交接 (防重复回, 两边都要守)

- **GitHub 工具 (这里)**: 只发固定"收到啦"、只记 `state.json`。只认 `sender.user_id == 2261363523`
  且 `message_type == private` 的消息; 按 msgId 去重, 回过/已在排队的绝不再回;
  发送拿不到 message_id 就按失败处理, 不记账, 下一轮再试。
- **本地巡查 (`~/workspace/qq-patrol/qq_patrol.py`, 每 10 分钟)**: 正式回复的那一方。
  它每轮先按老办法读会话最新一条; 如果最新一条是小号发的"收到啦", 就去读
  `state.json` 的排队, 按最老的先回。回复用引用回复 `[CQ:reply,id=<msgId>]`,
  川一眼就能看到回的是哪一句。
- **归属只认引用回复**: GitHub 工具只在会话最新一条引用了某条排队消息时,
  才把它标成已正式回。**不认纯文本小号消息**——早报图、手动发的消息都会被误认,
  代价是引用失败走纯文本回的那条会在 `state.json` 里多留几天, 但绝不会重复回。
- **旧的 10 分钟巡查现在不能停。** 新工具没端到端验通 (川发一条新私聊 →
  收到"收到啦" → 收到正式回复) 之前, 旧巡查是唯一能正式回的路。
  验通之后再由川决定旧巡查是保留、放慢还是停掉。

## 文件

- `patrol.py` — 巡查脚本 (`run` / `dry-run` / `selftest`), 只用标准库。
- `napcat_webui.py` — NapCat WebUI 会话客户端移植版
  (SHA256(token + ".napcat") 换 Credential → `/api/Debug/call` 调 OneBot,
  2026-12-31 实测的链路, 详见文件头注释)。
- `state.json` — 排队状态 `{"acked": {msgId: {time, ack_at, ack_msg_id}}, "replied": {msgId: time}}`。
- `../.github/workflows/qq-patrol.yml` — 每 5 分钟 + 手动触发 + `repository_dispatch`
  (`qq-private-message`, 二期用)。
- 读消息的路: `get_recent_contact`, 只看得到每个会话的最新一条,
  一轮内连发多条只能看到最新那条, 中间的可能漏掉 (这条路固有的, 不是 bug)。
  `get_msg_history` / `get_private_msg_history` 在此适配器上不支持。

## 部署 (还差人手动做的事)

> 以下两步必须走浏览器, 没法用脚本代劳, 没做完之前工作流跑起来会直接报错
> (退出码 2, 日志里写 auth_fail, 不会发错消息)。

1. **加 Secret**: 打开 `https://github.com/cliu20941-debug/chuan-open-source/settings/secrets/actions`
   → New repository secret → 名字填 `NAPCAT_WEBUI_TOKEN` → 值填 Railway napcat
   Deploy Logs 里最新的 WebUI token (取法见 `~/workspace/qq-qzone/TOKEN.md`,
   只记取法; 值绝不要贴到聊天或代码里)。
   可选再加一个 Variable `NAPCAT_WEBUI_URL` (默认已写死
   `https://napcat-production-9cfa8a06.up.railway.app`, 不加也行)。
2. **确认 Actions 已启用**: 公开仓库默认开着。打开仓库的 Actions 标签页,
   点 `QQ 私聊巡查` → Run workflow 手动跑一次, 看日志最后一行是
   `{"ok": true, ...}`。如果报 `auth_fail`, 回到第 1 步核对 Secret。
3. 以后 Secret 轮换 (token 变了) 时只改 Secret 里的值, 代码不用动。

## state.json 的隐私说明

这个仓库是公开的, `state.json` 和 Actions 日志所有人都能看, 所以:
- 只存 msgId 和时间戳, **绝不存消息内容** (连半个字都不存)。
- 脚本日志也只记 msgId / 时间 / 动作, 不记消息内容。
- 超过 7 天的条目每轮清理, 每类最多留 200 条。
- Token 只从 Secrets 读, 绝不进代码、日志或 `state.json`。

## 二期: 事件触发 (让"收到啦"进 1 分钟内)

路子就是小瑶瑶原来那套, 只是触发器从"5 秒轮询 /status"换成"事件直接发 dispatch":
NapCat 事件推送 → qq-relay → `repository_dispatch` → Actions 立刻跑一轮。
工作流文件已经在监听 `repository_dispatch` (`qq-private-message`), 只差中继那边的改动:

1. 在 Railway 项目 `diligent-elegance` 里找到 qq-relay 服务的部署地址
   (本地没记这个地址, 要在 Railway 控制台里看), 确认它还在跑、NapCat 还在往它推事件。
2. 在 GitHub 上建一个细粒度 PAT: 只选 `chuan-open-source` 这一个仓库,
   权限 **Contents: Read and write** (发 `repository_dispatch` 就要这个;
   经典 PAT 则要 `repo` scope)。Token 只显示一次, 记好。
3. 把 PAT 存进 Railway qq-relay 服务的环境变量, 名字 `GITHUB_PAT`。
4. 给 `qq-relay/server.js` 加十几行: 收到川的私聊事件 (现在计数的那个分支里)
   就 `POST https://api.github.com/repos/cliu20941-debug/chuan-open-source/dispatches`,
   头 `Authorization: Bearer $GITHUB_PAT`, 体
   `{"event_type": "qq-private-message", "client_payload": {}}`。
   注意: 中继仍不存消息内容、不回消息, 只多发一个触发信号。
5. 重新部署 qq-relay 服务 (**只动 qq-relay, 不动 NapCat, 不重启 NapCat**)。
6. 验证: 川在 QQ 发一条私聊, 1 分钟左右应收到"收到啦" (而不是等 5 分钟轮询);
   再确认正式回复照常来。验通之前, 一期的 5 分钟轮询照常跑 (双保险, 不会重复回,
   去重都按 msgId)。

## 回复内容以后能不能让工具自己回 (要川先定, 现在不做)

工具现在只会回固定的一句"收到啦", 正式回复靠小小瑶。想让工具自己正式回,
得接一个免费大模型, 评估结果如下, **都要川先点头才接, 现在一个都不接**:

- **Pollinations 文本接口** (`text.pollinations.ai`): 不用注册、不用 key,
  2026-12-31 实测能通, 但回的是"Free limit reached: 30 replies a day per network"
  (同一个出口 IP 每天限 30 次, 根本不够用); 而且川的私聊内容要发给第三方,
  隐私上要她先同意。
- **Hugging Face 推理接口**: 川有账号 (`liuchuan2026`), 但推理 Token 没存在这边,
  要她走安全卡片给; 免费额度也有限。
- **智谱 / 硅基流动 / Groq / Gemini 等**: 都要新注册账号、建 API Key 才能用,
  按规矩新注册要川先同意, 现在不碰。

## 排障

- 工作流日志报 `auth_fail` (退出码 2): Secret 没设或 token 失效,
  按上面"部署"第 1 步重取 Railway 日志里的最新 token 更新 Secret。
- 报 `api_fail` (退出码 1): NapCat 端点抖 (Remote end closed / IncompleteRead),
  脚本自带 5 次重试; 某一轮全失败时下一轮 (5 分钟后) 再跑, 不会把失败当成"没新消息"。
- `state.json` 回写失败 (push 冲突): 工作流会 `pull --rebase` 重试 3 次;
  仍失败会在 Actions 里显示红叉, 下一轮继续跑, 不会丢"收到啦" (只是排队晚一点同步)。
- 公开仓库 60 天无任何提交时 GitHub 会自动停掉定时任务; 巡查本身每轮有变化就提交,
  川长时间不发消息时记得留意 Actions 页有没有变灰 (到时手动点一下 Run workflow 即恢复)。
