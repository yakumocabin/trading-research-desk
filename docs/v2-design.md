# Research Desk v2 设计与接口约定

v1 是一条固定流水线：研究总监 → 取证 → 专家 → 多空 → 交易员 → 风控 → 组合经理 → 复核。v2 借鉴 ResearchOS，把它改成一个**研究部**。

- 每个岗位由一个可替换的模型担任，不再在背后悄悄换成别家厂商的模型。
- 研究按**覆盖项目**组织：一只股票一个项目，每次研究是一个版本。
- 团队房间按频道分开，你可以 @ 任何岗位发问，讨论可以转成任务。任务做完要经过复核，最后可以并入报告。
- 有绩效、资料库、额度面板，还有一个照看全局的**总助理**。

分工：**后端（desk/*.py、server.py、clients/）由 Codex 编写；界面（desk/ui/）由 Claude 编写。** 两边都以本文的 JSON 形状为准，改形状要先改本文。

---

## 0. 不变的约束

- 服务只绑定 127.0.0.1；保留 Host 头检查。除 `/api/health` 外，所有 `/api` 路由都要 Bearer token（`data/api_token.txt`）。
- v1 的路由全部保留，`clients/research_desk_client.py` 的现有方法不能失效。
- 不新增第三方依赖，只用 FastAPI、pydantic、标准库和 numpy。数据脚本用 `config.paths.ta_python` 运行（TradingAgents 的 venv，里面有 yfinance、pandas）。
- 密钥来自界面填写（按环境变量名存进 `data/model_keys.json`，Windows 下用 DPAPI 加密）或环境变量，界面填写的优先。密钥不通过 API 返回（只给是否已设置和结尾 4 位），不进日志、事件流和提示词，也不放进子进程的环境变量。
- Windows 优先：子进程用 `CREATE_NO_WINDOW`；结束进程树用 `taskkill /PID <pid> /T /F`。
- 面向用户的文字用中文；标识符和代码注释用英文。
- 所有 JSON 文件都原子写入（先写 `.tmp` 再 `replace`，沿用 `store._write_json`）。

## 1. 厂商、模型来源与岗位

### 1.1 模型来源（providers）

`config.toml` 的 `[providers.<id>]`。`kind` 为类型；`vendor` 为厂商，可省略，由 kind 或 model 推断。

| kind | 说明 | 关键字段 |
|---|---|---|
| `claude_cli` | Claude Code 无头模式 `claude -p` | `model`、`bin`（空 = 自动找桌面版自带的 claude.exe）、`web = true`（开放 WebSearch/WebFetch 工具，用于联网取证） |
| `anthropic_api` | Anthropic Messages API | `model`、`api_key_env`（默认 `ANTHROPIC_API_KEY`）、`base_url` 可选 |
| `codex` | Codex CLI `codex exec` | `model`、`reasoning`、`search = true`（联网）、`sandbox = "read-only" \| "workspace-write"`、`network = true`（workspace-write 时允许联网） |
| `openai_compat` | 任何 OpenAI 兼容的 `/chat/completions`，如 OpenAI、DeepSeek、通义千问、Kimi、智谱 | `base_url`、`model`、`api_key_env`、`vendor`、`reasoning`（可选，作为 `reasoning_effort` 发送） |
| `antigravity` | Antigravity CLI `agy`，stream-json 模式，提示词从标准输入传 | `model`（如 `gemini-4-hydrogen`，档位拼在后面成为 `gemini-4-hydrogen-high`）、`web = true`（只开网页搜索）、`reasoning`（岗位没设档位时用，默认 high）、`bin`（空 = PATH 里的 agy，或 `%LOCALAPPDATA%\agy\bin\agy.exe`） |

厂商 id：`claude`、`gpt`、`gemini`、`deepseek`、`qwen`、`kimi`、`glm`、`other`。

每个来源要回答：
- 是否可用及原因。`claude_cli`、`codex` 和 `antigravity` 用研究台专用的登录（`desk/agents.py`）：研究台问 CLI 自己有没有登录（`claude auth status --json`；Codex app-server 的 `account/read`，失败时用 `codex login status`；`agy login --status`，再用 `agy models` 看这个账户能用哪些模型，缓存 30 分钟），结果按 CLI 缓存 5 分钟，同一个 CLI 的各个模型共享。Antigravity 的账户用不了某张卡片的模型时，只有那张卡片不可用。API 类只检查有没有密钥，不联网。用户在“模型来源”页点“测试”时，API 来源才请求厂商的 `/models`，确认密钥有效、配置的模型名在列表里；CLI 来源让模型回复一个词。
- `how_to_enable`：不可用时告诉用户怎么启用的一句中文，例如“在「模型来源」页点「登录」，用你的 Claude 账户登录研究台”。API 来源在 `describe()` 里带 `key`（是否已设、来源、结尾 4 位）；CLI 来源带 `login`（是否登录、方式、套餐、邮箱、旧令牌、登录窗口的状态，以及在自己终端里登录的命令）。

**配置合并**：`settings()` 以 `config.example.toml` 为底，再深度合并用户的 `config.toml`。这样新增的来源会自动出现，用户改过的值保持不变。v1 的 `[roles]` 段不再使用；有它也忽略。

### 1.2 岗位（positions）与担任者（holders）

岗位就是 `roles.ROLES` 里的 17 个角色，再加 2 个：

- `engineer` 执行端（Engineer）：写代码、跑计算、取数据，不做投资判断。默认由 Codex 担任，`workspace-write` 沙盒。
- `commander` 总助理（Commander）：照看所有覆盖项目和你的一天。

**岗位一开始都空着**（2026-12-13 起）：`config.example.toml` 的 `[org]` 和 `[org.backups]` 是空的，由用户在组织页给每个岗位选模型（也可以把空着的岗位一次设成同一个模型），或在 `config.toml` 里预设。没有担任者的岗位 `source` 是 `"none"`，状态写“还没有安排模型”，预检把它当作不可用。v1.0 留下的研究台（有 `data/org.json` 或运行记录）第一次用 v2 启动时，`org.adopt_legacy_defaults()` 把下表写进 `org.json` 里用户没设过的岗位，原来的安排不变；`org.json` 记 `version: 2`，以后不再写。

v1.0 的默认担任者，现在是 README 里建议的安排：

| 岗位 | v1.0 默认 / 建议 | 备选 |
|---|---|---|
| director、research_manager、portfolio_manager | claude_opus（Claude Opus 5.5；原为 Claude Fable 5.2，用户的订阅用 Fable 要另购用量额度，2026-12-12 改） | claude_api_opus |
| equity、quant、macro、risk、bull、bear、trader、thesis、commander | claude_opus（Claude Opus 5.5） | claude_api_opus |
| aggressive、conservative、neutral | claude_sonnet（Claude Sonnet 5.5） | claude_api_opus |
| web_researcher | claude_sonnet_web（Claude Sonnet 5.5 · 联网） | — |
| reviewer | gpt_astra（GPT-6.3-Astra） | gpt_sol |
| challenger | gpt_sol（GPT-6.2-Sol；Codex 目录里还没有 6.3 版的 Sol） | gpt_astra |
| engineer | codex_engineer（Codex · GPT-6.3-Astra，可写） | — |

原则：研究和写作由 Claude 担任；复核和挑战由另一家厂商担任，保证独立；Codex 是执行端。**备选只用同一家厂商**，不会在背后把研究员换成别家模型。

有效担任者 = 项目覆盖（project.holders）> 组织设置（`data/org.json`）> config `[org]` 预设（默认为空）。都没有时岗位空着。

**不可用时**：运行开始前做一次预检，检查本次流程要用的岗位。只要有一个岗位的担任者和备选全都不可用，运行就进入 `blocked` 状态。`run.blocked` 列出每个这样的岗位和原因，同时发一条事件，总助理的“需要你”里也会出现。用户登录、在组织页换人或设置项目覆盖之后，调 `/resume` 继续；已完成的任务不会重跑。运行中途遇到同样情况也一样：停下，状态 `blocked`，不占用线程。

### 1.3 独立性

作者岗位（ideas/plan/build 阶段）实际所用模型的厂商集合，如果包含复核员的厂商，就标记 `independent_review=false` 并告警。v1 的逻辑照旧，但按实际 vendor 计算，不按 chain 计算。

## 2. 覆盖项目（projects）

`data/projects/<pid>.json`：

```json
{"id": "p-600036", "name": "招商银行", "kind": "个股", "symbol": "600036.SS",
 "status": "active", "created": "…", "updated": "…",
 "holders": {"equity": "gpt_sol"},
 "defaults": {"peers": [], "rf": null, "horizon": "6–12 个月", "debate_rounds": 2, "risk_rounds": 2},
 "counters": {"T": 31, "D": 4, "F": 9},
 "sample": false}
```

- `kind`：`个股` | `行业` | `组合` | `沙盒`。沙盒项目用于测试，可以把所有岗位覆盖成任何模型。
- 创建运行时，`project` 可以显式给出；不给就按 symbol 找到或新建个股项目。新运行继承项目的 `defaults`，请求里显式给的值优先。
- 编号 T（任务）、D（决定）、F（异议）在**项目内**递增，比如 `T-031`。用进程内锁保护计数器。
- 迁移：启动时给没有 `project` 的旧运行按 symbol 归入项目，并为旧运行补建台账（见第 3 节）。迁移必须幂等。
- 克隆：`POST /api/projects/{pid}/clone {"run": "<run id>"}`，或命令行 `python -m desk clone RUN --project PID`。把一个运行复制到另一个项目，生成新的运行 id，并标 `sample: true`。沙盒用它准备样例数据。

## 3. 台账：任务 T、决定 D、异议 F

### 3.1 任务

存在运行目录的 `ledger.json` → `tasks`：

```json
{"id": "T-012", "title": "用 11% 股权成本重算剩余收益估值", "owner": "equity",
 "kind": "pipeline", "stage": "ideas", "channel": "research",
 "status": "done", "holder": "claude_opus", "model": "Claude Opus 5.5", "vendor": "claude",
 "created": "…", "started": "…", "finished": "…", "seconds": 42,
 "origin": "pipeline", "role_id": "equity", "detail": "…", "result_md": "…",
 "claims": ["C-EQ-9"], "sources": ["S40"],
 "review": {"status": "passed", "task": "T-013", "findings": []},
 "reviews": null, "parent": null, "error": null}
```

- `kind`：`pipeline`（流水线里的一次角色调用）| `analysis`（讨论里来的分析任务）| `compute`（交给执行端写代码计算）| `review`（复核一个任务）。
- `status`：`proposed`（等你批准）| `queued` | `working` | `done` | `failed` | `stopped` | `rejected`。
- `origin`：`pipeline` | `chat` | `user`。
- `review.status`：`pending` | `passed` | `objected` | `none`（复核类任务自己不再被复核）。流水线任务在 Verify 之后回填：它的结论没有被判成立的异议就是 `passed`，否则是 `objected`。
- 流水线里每次 `Pipeline.call()` 都生成一个任务。事件带上 `task` 字段。旧运行按 roster 补建。

### 3.2 决定

存在 `ledger.json` → `decisions`：

```json
{"id": "D-002", "kind": "approve", "by": "你", "text": "批准 Plan，继续 Build", "stage": "plan", "t": "…", "refs": []}
```

`kind` 的取值：
- `approve`：闸门放行；
- `spec`：改规格卡；
- `final`：组合经理定评级；
- `revision`：修订决策；
- `ruling`：复核员裁决汇总；
- `tasks`：批准或拒绝讨论任务。

### 3.3 异议

异议仍存在 `claims.json` 的 `objections` 里，但每条增加两个字段：`fid`（如 `F-003`）和 `level`。
- `level` 为 `blocking`（阻断）的情况：`severity == "致命"`；或 `severity == "重要"` 且所挂结论的重要性是 `决定性`。
- 其余为 `advisory`（建议）。
- 用户提异议时可以直接给 `level`。

`GET /api/runs/{id}/findings` 返回拍平后的列表：

```json
{"findings": [{"fid": "F-003", "id": "C-PM-2-O1", "claim_id": "C-PM-2", "claim_text": "…", "claim_role": "portfolio_manager",
   "by": "挑战者", "by_role": "challenger", "level": "blocking", "severity": "致命", "kind": "逻辑",
   "text": "…", "status": "upheld", "response": "…", "stance": "接受", "ruling": "成立", "ruling_note": "…", "t": "…"}],
 "open": {"blocking": 0, "advisory": 2}}
```

拍平后的 `status` 由原字段推导：
- 有 ruling：`成立` → `upheld`，`驳回` → `dismissed`；
- 没有 ruling：已回应为 `answered`，否则为 `open`。

“未解决”指 `open` 和 `answered`。

## 4. 频道与事件

频道（`GET /api/meta` 给出成员和牵头人）：

| id | 名称 | 成员 | 牵头 |
|---|---|---|---|
| `all` | 全员 | 所有岗位 + 系统消息 | portfolio_manager |
| `research` | 研究 | director、web_researcher、equity、quant、macro、risk、engineer | director |
| `debate` | 多空 | bull、bear、research_manager（配对：多 ↔ 空） | research_manager |
| `committee` | 投委 | trader、aggressive、conservative、neutral、thesis、portfolio_manager | portfolio_manager |
| `verify` | 复核 | reviewer、challenger，以及作者对异议的回应 | reviewer |

事件新增的字段：`channel`、`task`、`role`、`model`（显示名）、`vendor`。
- 系统事件的 channel 为 `all`。
- `xxx~respN` 和 `reviewer~rulingN` 属于 `verify`。
- 旧事件没有 channel 时，界面按角色自行推断，后端不改写旧文件。

事件新增的 kind：

| kind | 含义 | 字段 |
|---|---|---|
| `user_msg` | 你在房间里说的话 | `to`（岗位列表，`["*"]` 表示频道内所有人）、`mode` |
| `chat` | 岗位的回复 | `reply_to`（seq）、`text` 为 markdown 正文、`suggested_tasks` |
| `task` | 任务状态变化 | `task`、`tasks`、`status` |
| `decision` | 新的决定 | `decision`（D-id） |
| `finding` | 新的异议 | `fid`、`level` |
| `blocked` | 运行被卡住 | `blocked` |
| `stopped` | 运行被你停止 | — |

## 5. 房间里的对话和任务（后端第二批）

### 5.1 发言

`POST /api/runs/{id}/chat`，请求体：

```json
{"text": "如果股权成本用 11%，评级会变吗？", "channel": "all", "to": ["equity"], "mode": "brief"}
```

立即返回 `202 {"seq": 812, "routed_to": ["equity"]}`，回复异步写进事件流。

路由：
- `to` 非空：这些岗位回答，最多 4 个。`["*"]` 表示频道内所有岗位都用一两句话回答，并发上限 4。
- `to` 为空：频道牵头人回答。

模式：
- `brief`（日常）：每个回答不超过 3 句。
- `deep`（深入讨论）：牵头人先充分回答，并在 `ask` 里点名至多 2 个岗位；被点名的岗位看到前面的回答后作答，可以反对；最后牵头人用 2–3 句收束。

回答者看到的上下文：
- 角色简介（brief）和规格卡；
- 当前结论（评级、价值区间、方案一句话）；
- 自己和组合经理此前的输出（截断）；
- 来源清单（只有标题）；
- 本频道最近 20 条对话；
- 你的问题。

回答要遵守数字标记规则：`[S#]`、`[计算]`、`[推断]`。输出 JSON：

```json
{"reply_md": "…", "ask": ["bear"], "suggested_tasks": [{"title": "…", "owner": "equity", "kind": "compute", "detail": "…"}]}
```

对话本身不进结论台账。要形成结论，必须变成任务并通过复核。

### 5.2 讨论转任务

`POST /api/runs/{id}/chat/to-tasks {"channel": "all"}` → `202`。频道牵头人读最近的讨论（上次转任务之后，最多 40 条），提出 1–5 个任务，状态 `proposed`，并发一条 `task` 事件：“研究经理把讨论整理成 3 个任务，等你批准”。

任务接口：
- `GET /api/runs/{id}/tasks` 列出全部任务。
- `POST /api/runs/{id}/tasks {"title", "owner", "kind": "analysis" | "compute", "detail", "approve": false}` 由你直接派任务。
- `POST /api/runs/{id}/tasks/{tid}/approve` → 202，开始执行；`POST .../reject` → 拒绝。批准和拒绝都记一条 D。
- `POST /api/runs/{id}/tasks/{tid}/review` → 202，复核失败或被停止（`review.status` 为 `failed` / `stopped`）的已完成任务重新复核，分析不重做；其他情况 409。（2026-12-12 加）
- `POST /api/runs/{id}/objections/{oid}/ruling` `{"ruling": "成立" 或 "驳回", "note": ""}` → 你裁决一条没有裁决的异议；运行中、已裁决返回 409，找不到返回 404。返回 `blocking_left`。（2026-12-12 加）
- `POST /api/runs/{id}/finalize` → 202，报告因阻断异议停在初稿（`report_hold`）且已全部裁决时定稿，不调用模型；否则 409。（2026-12-12 加）

### 5.3 执行任务

`analysis`：
1. 负责岗位按 detail 作答，输出 `{"result_md", "one_liner", "claims": [...]}`，结论入台账，并挂上任务 id。
2. 自动生成复核任务“T-0yy 审阅 T-0xx”，由复核员担任。
3. 先做机器核对（数字在不在来源里、算式能不能复算），再由复核员判断，输出 `{"verdict": "通过" | "有异议", "findings": [{claim_id, severity, kind, text}]}`。异议入台账，带 F-id。
4. 回填原任务的 `review`。

`compute`：
1. 执行端（engineer）在 `runs/<id>/work/T-0xx/` 里写 Python 并运行（用 ta_python）。它可以读运行目录里的 ground 数据，也可以调用 `desk/tools/ri_model.py` 等脚本。产出 `result.json` 和 `result.md`，脚本和输出一起保留。
2. `result.md` 登记为来源（kind=`计算`，origin=“执行端 · <模型>”）。
3. 负责岗位基于这个来源解读，后续步骤同 analysis。

执行端提示词必须写明：只计算，不做投资判断；所有数字要写出来源文件或算式。

### 5.4 并入报告

`POST /api/runs/{id}/revise {"note": "…"}` → 202。组合经理阅读已完成、已复核的讨论任务和未解决的异议，修订最终决策（沿用 `decide(revision=…)`），记一条 D（kind=revision），然后重建报告（final），并更新 `result`。

## 6. 停止

- `POST /api/runs/{id}/stop`：queued、running、paused 的运行设置取消标记，结束主流程及所属后台工作，状态改为 `stopped`，发事件“已被你停止”。其他状态只停止后台工作，保留运行状态，发事件“已停止进行中的对话和任务”。之后仍可新开对话和任务。
- `POST /api/stop-all`：对所有 queued / running / paused 的运行，以及进行中的对话、任务、修订和总助理回复，做同样的事，返回 `{"stopped": [运行编号和工作编号]}`。
- 实现要点：providers 改用 `Popen`，把进程登记到以运行 id 或工作编号（如 `<run>/chat-812`、`<run>/task-T-012`、`@commander/2`）为键的注册表（`desk/procs.py`）；取消时用 taskkill 结束整棵进程树。
- `/cancel` 保留，改成 `/stop` 的别名。

## 7. 全局接口

### 7.1 元数据与状态

`GET /api/meta`：

```json
{"version": "0.2.0",
 "stages": [{"id": "frame", "name": "Frame", "zh": "立题", "desc": "问题、标的、同业和方法"}],
 "positions": {"equity": {"name": "股票研究专家", "en": "Equity Research", "stage": "ideas", "duty": "…", "group": "specialist", "unit": "research", "channel": "research", "prefix": "EQ"}},
 "units": [{"id": "research", "name": "研究组", "positions": ["director", "web_researcher", "equity", "quant", "macro", "risk"]},
           {"id": "debate", "name": "多空辩论", "positions": ["bull", "bear", "research_manager"]},
           {"id": "committee", "name": "投委会", "positions": ["trader", "aggressive", "conservative", "neutral", "thesis", "portfolio_manager"]},
           {"id": "review", "name": "复核组", "positions": ["reviewer", "challenger"]},
           {"id": "support", "name": "执行与助理", "positions": ["engineer", "commander"]}],
 "channels": [{"id": "all", "name": "全员", "members": ["…"], "lead": "portfolio_manager"}],
 "vendors": {"claude": {"name": "Claude"}, "gpt": {"name": "GPT"}, "gemini": {"name": "Gemini"}, "deepseek": {"name": "DeepSeek"}, "qwen": {"name": "通义千问"}, "kimi": {"name": "Kimi"}, "glm": {"name": "智谱"}, "other": {"name": "其他"}}}
```

各阶段的 desc：
- frame：问题、标的、同业和方法
- ground：行情、财报、公告和外部事实
- ideas：估值设定，四位专家分析
- plan：多空辩论、研究经理裁决、交易方案
- build：风控辩论、论点检验、组合经理决策
- verify：机器核对、独立复核、异议裁决、定稿

`GET /api/hub`：

```json
{"online": true, "version": "0.2.0", "host": "127.0.0.1:8765",
 "vendors": [{"id": "claude", "name": "Claude", "available": false, "providers": 6}, {"id": "gpt", "name": "GPT", "available": true, "providers": 5}],
 "working": 2, "needs_you": 3}
```

`GET /api/working`：

```json
{"items": [{"run": "…", "project": "p-600036", "project_name": "招商银行", "role": "equity", "name": "股票研究专家",
            "model": "Claude Opus 5.5", "vendor": "claude", "task": "T-012", "title": "…", "since": "…"}]}
```

### 7.2 额度

`GET /api/quota`：

```json
{"vendors": [
  {"vendor": "claude", "name": "Claude", "source": "来自 CLI 输出", "five_hour": {"left": null, "resets_at": null}, "week": {"left": null, "resets_at": "2026-12-17T12:00:00+08:00"}, "updated": "…"},
  {"vendor": "gpt", "name": "Codex", "source": "来自本机 Codex CLI 缓存", "five_hour": {"left": 1.0, "resets_at": "…"}, "week": {"left": 0.84, "resets_at": "…"}, "updated": "…"},
  {"vendor": "gemini", "name": "Gemini", "source": "厂商未提供", "five_hour": null, "week": null}]}
```

- Codex：读 `~/.codex/sessions/**/rollout-*.jsonl` 里最近的 `token_count` 事件的 `rate_limits`：优先按 `window_minutes` 识别窗口（300 为 5 小时、10080 为一周，本机 primary 也可能是一周）；缺少窗口长度时以 primary 为 5 小时、secondary 为一周，`left = 1 - used_percent/100`；重置时间可能是绝对时间，也可能是相对秒数。以本机真实文件格式为准。
- Claude：claude_cli 调用时若 CLI 输出里带限额信息，就缓存起来；没有就是 null。
- 只列出配置里出现的厂商。

### 7.3 组织

`GET /api/org`：

```json
{"positions": [{"id": "equity", "name": "股票研究专家", "en": "Equity Research", "unit": "research", "stage": "ideas", "duty": "…",
   "holder": "claude_opus", "holder_label": "Claude Opus 5.5", "vendor": "claude", "available": false, "status": "…",
   "backups": ["claude_api_opus"], "default": "claude_opus"}],
 "providers": [{"id": "claude_opus", "kind": "claude_cli", "agent": true, "vendor": "claude", "model": "claude-opus-5-5",
   "label": "Claude Opus 5.5", "available": false, "status": "…", "web": false, "how_to_enable": "…"}]}
```

- `PUT /api/org/{position} {"holder": "gpt_sol", "backups": []}`：修改组织设置，返回更新后的岗位。
- `POST /api/providers/refresh`：重新探测所有来源。
- `agent: true` 表示 CLI 智能体（claude_cli、codex、antigravity），`false` 表示纯 API。

### 7.4 项目

- `GET /api/projects` → `{"projects": [{…项目字段, "latest": {"run", "status", "stage", "rating", "rating_en", "fair_value", "price", "date", "one_liner"}, "runs": 3, "needs_you": 1, "working": true}]}`
- `POST /api/projects {"name", "symbol", "kind"}` → 项目
- `GET /api/projects/{pid}` → 项目，外加：
  - `runs`：运行摘要 `{id, created, status, stage, question, result, price, has_report}`
  - `history`：`[{run, date, rating, rating_en, fair_low, fair_high, price}]`
  - `triggers`：`[{label, kind: "entry" | "stop", price, last, last_date, hit}]`
  - `findings_open`：`{blocking, advisory}`
- `PATCH /api/projects/{pid} {"name", "status", "holders", "defaults"}`：holders 里某个岗位给 null，表示删除该岗位的项目覆盖。
- `POST /api/runs` 新增可选字段 `project`；`GET /api/runs?project=pid` 按项目过滤。

### 7.5 需要你、今天、总助理（后端第二批）

`GET /api/inbox`：

```json
{"count": 3, "items": [{"id": "gate:<run>", "kind": "gate", "project": "p-600036", "project_name": "招商银行", "run": "…",
  "title": "Plan 阶段完成，等你批准", "detail": "…", "t": "…",
  "actions": [{"label": "批准继续", "method": "POST", "url": "/api/runs/<id>/advance", "body": {"stage": "plan"}}]}]}
```

kind 的取值：
- `gate`：等你批准阶段
- `blocked`：岗位不可用
- `tasks`：有讨论任务等你批准
- `rework`：任务复核有阻断异议
- `trigger`：最新方案里的买入价或止损价被触发，用收盘价判断
- `failed`、`interrupted`：运行失败或中断

价格由 `desk/prices.py` 提供：用 ta_python 取最新收盘价，缓存在 `data/prices.json`，30 分钟内不重取。接口最多等 2 秒；过期就先返回缓存，再在后台刷新。

今日清单存在 `data/today.json`：
- `GET /api/today` → `{"date", "items": [{"id", "text", "tag", "done", "created"}]}`
- `POST /api/today {"text", "tag"}` 新增
- `PATCH /api/today/{id}` 修改
- `DELETE /api/today/{id}` 删除
- `POST /api/today/clear` 清掉已完成的条目

总助理（担任者为 commander 岗位）：
- `POST /api/commander {"text"}` → `202 {"id"}`。回复异步生成。
- `GET /api/commander?after=<id>` → `{"messages": [{"id", "role": "user" | "commander", "text", "t", "status": "thinking" | "done" | "error", "model", "actions": [...]}], "holder": {...}}`
- `DELETE /api/commander`：开始新对话，旧记录归档。

总助理看到的上下文：当前时间、各项目摘要（最新评级、价值区间、触发价）、需要你的事项、今日清单、最近的决定，以及最近 10 轮对话。它输出：

```json
{"reply_md", "actions": [{"type": "start_run" | "open_project" | "open_run" | "approve_gate" | "add_today", "label", …参数}]}
```

动作只是建议，界面显示成按钮，你点了才执行。

### 7.6 绩效（后端第二批）

`GET /api/performance?project=&days=30`：

```json
{"window_days": 30, "project": null,
 "objectives": [{"title": "每个数字可追溯", "items": [{"label": "引用的数字在来源中找到", "value": 0.76}, {"label": "算式复算一致", "value": 1.0}, {"label": "正文数字带标记", "value": 0.7}]},
                {"title": "复核独立且有效", "items": [{"label": "作者与复核员来自不同厂商", "value": 0.0}, {"label": "阻断异议在定稿前解决", "value": 1.0}]},
                {"title": "评级经得起检验", "items": [{"label": "满 20 个交易日的评级方向命中", "value": null, "note": "样本不足"}]}],
 "positions": [{"id": "portfolio_manager", "name": "组合经理", "holders": ["Claude Fable 5.2"], "vendor": "claude", "level": "L1",
                "done": 4, "first_pass": 0.75, "reworked": 1, "flagged": 0, "feedback": 2, "standing": "strong"}],
 "track_record": [{"run", "project", "name", "date", "rating", "price", "fair_low", "fair_high", "now", "now_date", "ret", "bench_ret", "excess", "days", "verdict": "too_early" | "hit" | "miss"}],
 "recognition": [{"role", "name", "vendor", "run", "project_name", "fid", "text"}]}
```

指标口径：
- `done`：已完成的任务数。
- `first_pass`：经过复核的任务里一次通过的比例。
- `reworked`：该岗位的结论被判成立的异议数。
- `flagged`：该岗位提出、最后被判成立的异议数。
- `feedback`：你给该岗位的 +1 / −1 之和。
- `standing`：
  - `strong`：done ≥ 3、first_pass ≥ 0.9、feedback ≥ 0；
  - `improve`：first_pass < 0.6 或 feedback < 0；
  - `steady`：其他情况；
  - 没有数据时为 null。
- `level`：done ≥ 30 且 first_pass ≥ 0.9 时为 L2，否则为 L1。
- `verdict`：
  - 不足 20 个交易日为 `too_early`；
  - 增持或买入：超额收益 > 0 算命中；
  - 减持或卖出：超额收益 < 0 算命中；
  - 持有：超额收益的绝对值 ≤ 5% 算命中。
- `recognition`：被判成立的阻断异议，记在提出者名下。

`POST /api/runs/{id}/feedback {"seq" | "task", "value": 1 | -1, "note"}`：存到 `data/feedback.jsonl`。

### 7.7 资料库（后端第二批）

`GET /api/repository?q=&project=`：

```json
{"reports": [{"run", "project", "project_name", "name", "symbol", "date", "rating", "rating_en", "fair_value", "pdf", "html"}],
 "sources": [{"run", "project", "project_name", "sid", "title", "kind", "origin", "as_of", "url"}], "total_sources": 312}
```

`q` 在标题和来源正文里匹配，大小写不敏感；sources 最多返回 200 条。

## 8. 运行状态的补充字段

`GET /api/runs/{id}` 在 v1 的基础上增加：

- `project`、`sample`
- `holders`：`{role: {provider, label, vendor, available, status, source: "project" | "org" | "default" | "none"}}`，读取时计算，不存盘。`"none"` 表示岗位还没有安排模型（provider 为空字符串）
- `blocked`：`{roles: [{role, provider, reason}], t}`，或 null
- `ledger`：`{"tasks": 31, "working": 1, "proposed": 0, "findings": {"open_blocking": 0, "open_advisory": 2, "total": 9}}`

状态的取值：queued、running、paused、blocked、done、failed、stopped、interrupted（旧的 cancelled 视同 stopped）。

## 9. 界面（Claude）

三栏布局，样式参照 ResearchOS：暖纸色底，标题和正文用衬线字体 Noto Serif SC，每个厂商一个发光圆球作头像。

- **左栏**：
  - 品牌与在线状态；
  - 额度面板；
  - 研究部（组织、绩效、资料库）；
  - 正在工作；
  - 覆盖项目；
  - 总助理入口，带“需要你”角标。
- **中栏**，顶部是“团队房间 · 任务 · 报告 · 来源”切换：
  - 团队房间：频道页签、消息流，以及发言框（@ 岗位、日常 / 深入讨论、讨论转任务）；
  - 任务：按状态分列的看板，可批准任务、并入报告。
- **右栏**：
  - 厂商计数；
  - 阶段卡：当前阶段高亮，后续步骤折叠；
  - 规格卡；
  - 结论与异议；
  - 团队结构。
- **独立页面**：项目概览（评级历史、触发价、版本列表）、组织、绩效、资料库、新建研究。

## 10. 不在这一版

学习伙伴（按三个深度讲解）、知识管理员（术语表、标记过期资料）、外部智能体席位（通过信箱或 API 接入 Cowork / Claude Code 会话）、界面语言切换、财报日自动重跑。这些放到下一版。
