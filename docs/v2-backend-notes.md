# Research Desk v2 后端交接

从项目进入某次研究后，房间消息、任务进度、决定和异议都可从运行的 SSE 流读取。研究完成后仍可继续讨论。用户批准分析或计算任务后，任务产出结论，复核员逐条提出异议。用户再点「并入报告」时，组合经理读取已复核的任务和未解决异议，更新评级及最终报告。

## 模块与数据

| 文件 | 负责的工作 |
|---|---|
| `config.example.toml`、`desk/config.py` | 14 个默认来源、19 个岗位、同厂商备选。默认表与可选的用户配置递归合并，列表整体覆盖，忽略 v1 的角色链。用户覆盖文件只读。 |
| `desk/providers.py`、`desk/quota.py` | CLI 和 API 请求、共享登录探测、错误摘要、CLI 额度。API 来源按配置的环境变量取密钥。 |
| `desk/org.py`、`desk/roles.py` | 岗位元数据、频道、职责、有效担任者、预检。沿用原有角色表和研究输出格式。 |
| `desk/projects.py` | 按股票代码归档、继承默认规格、项目内编号、旧运行迁移、克隆样例及重映射关联编号。 |
| `desk/store.py`、`desk/ledger.py` | 运行状态、顺序事件、来源、任务、决定、结论及异议。历史台账按 roster、角色输出与结论补建。 |
| `desk/pipeline.py`、`desk/ground.py`、`desk/evidence.py` | 研究与数据脚本调度、停止和恢复、按实际厂商判断独立性、机器核对。讨论任务可单独核对自己的结论。 |
| `desk/procs.py`、`desk/jobs.py` | 子进程树、超时、主运行和后台工作的所有权。队列中的工作和正在等待 API 的工作也有编号。 |
| `desk/privacy.py` | 统一隐藏密钥样式的文本。CLI 诊断保留单行末尾 300 字符，HTTP 错误保留消息末尾 200 字符。 |
| `desk/model_jobs.py`、`desk/room.py` | 岗位模型调用、按频道对话、整理讨论、批准和拒绝、计算与解读、机器核对和模型复核、修订。 |
| `desk/render.py` | 在运行锁内截取报告输入，在可停止的子进程里调用既有报告生成器，随后发布成品。 |
| `desk/prices.py`、`desk/inbox.py`、`desk/dashboard.py` | 行情缓存、交易触发、需要你处理的事项、项目概览与角标。 |
| `desk/today.py`、`desk/commander.py` | 当日清单、总助理对话、建议动作、归档和中断恢复。 |
| `desk/performance.py`、`desk/repository.py` | 岗位绩效、收益对照、异议贡献、报告及来源正文检索。 |
| `desk/server.py`、`desk/__init__.py`、`desk/__main__.py` | v0.2.0 接口、启动迁移和恢复、回环地址绑定、命令行迁移与克隆。 |
| `clients/research_desk_client.py` | 仅依赖标准库的 Python 客户端，覆盖下列接口及原有下载、等待和订阅操作。 |
| `tests/test_backend.py` | 临时存储、假模型、模拟行情和报告生成、真实休眠子进程、路由函数测试。 |

项目文件在 `data/projects/<pid>.json`，组织覆盖在 `data/org.json`。每次研究的 `ledger.json` 存 T、D 和复核关联，`claims.json` 存结论以及 F。项目间克隆保留报告和角色输出，并给目标项目分配编号。迁移保留原事件流，重复迁移沿用已有编号。

在服务启动时会迁移，也可显式执行以下命令。示例中的编号需要替换。

```powershell
.venv\Scripts\python.exe -m desk migrate
.venv\Scripts\python.exe -m desk clone RUN_ID --project p-example
```

## HTTP 接口

服务默认地址为 `http://127.0.0.1:8765`。除健康检查外，所有接口均要求 `Authorization: Bearer <token>`，并检查 Host。表中路径统一省略 `/api`；`R` 表示 `/runs/{id}`，`P` 表示 `/projects/{pid}`。响应示例选取调用方常用字段，完整对象字段见设计稿和服务的 `/openapi.json`。单个项目和任务的写入接口直接返回对象。

### 全局、组织与项目

| 方法与路径 | 请求示例 | 响应示例 |
|---|---|---|
| GET /health | 无 | `{"ok":true,"version":"0.2.0"}` |
| GET /meta | 无 | `{"version":"0.2.0","stages":[{"id":"ideas","name":"Ideas","zh":"专家","desc":"估值设定，四位专家分析"}],"positions":{"equity":{"channel":"research","prefix":"EQ"}},"units":[{"id":"research"}],"channels":[{"id":"research","lead":"director"}],"vendors":{"gpt":{"name":"GPT"}}}` |
| GET /hub | 无 | `{"online":true,"version":"0.2.0","host":"127.0.0.1:8765","vendors":[{"id":"gpt","name":"GPT","available":true,"providers":5}],"working":1,"needs_you":2}` |
| GET /working | 无 | `{"items":[{"run":"r1","project":"p-a","project_name":"示例","role":"equity","name":"股票研究专家","model":"Claude Opus 5.5","vendor":"claude","task":"T-001","title":"复算","since":"2026-12-12T09:00:00+09:00"}]}` |
| GET /quota | 无 | `{"vendors":[{"vendor":"gpt","name":"Codex","source":"来自本机 Codex CLI 缓存","five_hour":null,"week":{"left":0.84,"resets_at":null},"updated":null}]}` |
| GET /org | 无 | `{"positions":[{"id":"equity","holder":"claude_opus","backups":["claude_api_opus"],"available":true}],"providers":[{"id":"claude_opus","agent":true,"vendor":"claude","how_to_enable":"…"}]}` |
| PUT /org/{position} | `{"holder":"gpt_sol","backups":["gpt_astra"]}` | `{"id":"equity","holder":"gpt_sol","source":"org","backups":["gpt_astra"]}` |
| POST /providers/refresh | 无 | `{"providers":[{"id":"gpt_sol","available":true,"status":"可用"}]}` |
| GET /providers | 可选 `?refresh=true` | `{"providers":[],"roles":{"reviewer":["gpt_astra","gpt_sol"]},"team":{},"stages":[]}` |
| POST /projects | `{"name":"示例","symbol":"AAA","kind":"个股"}` | 201，`{"id":"p-aaa","symbol":"AAA","name":"示例","counters":{"T":0,"D":0,"F":0}}` |
| GET /projects | 无 | `{"projects":[{"id":"p-aaa","latest":{"run":"r1","one_liner":"等待新财报"},"runs":1,"working":false,"needs_you":0}]}` |
| GET P | 无 | `{"id":"p-aaa","runs":[{"id":"r1","has_report":true}],"history":[{"run":"r1","rating":"持有"}],"triggers":[{"kind":"entry","label":"第一批","price":10,"last":11,"last_date":"2026-12-11","hit":false}],"findings_open":{"blocking":0,"advisory":1}}` |
| PATCH P | `{"holders":{"equity":null},"defaults":{"peers":["BBB"],"risk_rounds":1}}` | `{"id":"p-aaa","holders":{},"defaults":{"peers":["BBB"],"risk_rounds":1}}` |
| POST P/clone | `{"run":"r1"}` | 201，`{"id":"r2","project":"p-aaa","sample":true,"links":{"self":"/api/runs/r2"}}` |
| GET /inbox | 无 | `{"count":1,"items":[{"id":"tasks:r1","kind":"tasks","project":"p-aaa","project_name":"示例","run":"r1","title":"1 个任务等待批准","detail":"复算","t":"2026-12-12T09:00:00+09:00","actions":[{"label":"去批准","method":"GET","url":"#/r/r1/tasks","body":{}}]}]}` |
| POST /stop-all | 无 | `{"stopped":["r1","r1/task-T-001","@commander/2"]}` |

### 运行、房间与报告

| 方法与路径 | 请求示例 | 响应示例 |
|---|---|---|
| POST /runs | `{"symbol":"AAA","project":"p-aaa","mode":"gated","peers":[]}` | 201，`{"id":"r1","status":"queued","links":{"self":"/api/runs/r1"}}` |
| GET /runs | 可选 `?project=p-aaa` | `{"runs":[{"id":"r1","project":"p-aaa","status":"done"}]}` |
| GET R | 无 | `{"project":"p-aaa","sample":false,"blocked":null,"holders":{"equity":{"provider":"claude_opus","label":"Claude Opus 5.5","vendor":"claude","available":true,"status":"可用","source":"default"}},"ledger":{"tasks":1,"working":0,"proposed":0,"findings":{"open_blocking":0,"open_advisory":0,"total":0}}}` |
| GET R/events | `?after=810` | `{"events":[{"seq":811,"who":"system","kind":"done","text":"研究完成，报告已定稿"}]}` |
| GET R/stream | `?after=810` | `text/event-stream`，每条含顺序 id 和 JSON data |
| GET R/claims | 无 | `{"claims":[{"id":"C-EQ-1","role":"equity","task":"T-001","objections":[]}]}` |
| GET R/sources | 无 | `{"sources":[{"id":"S1","title":"计算明细","kind":"计算"}]}` |
| GET R/sources/{sid} | 无 | `{"id":"S1","title":"计算明细","text":"…"}` |
| GET R/roles/{role} | 岗位带井号时做 URL 编码 | 角色的原始 JSON 输出 |
| POST R/advance | `{"spec_patch":{"rf":2},"note":"继续","stage":"plan"}`；`spec_patch` 与新建研究同样限制，`stage` 可选，与当前闸门不同时 409 | `{"ok":true,"continuing_after":"plan"}` |
| POST R/objections | `{"claim_id":"C-EQ-1","text":"利率假设需要依据","level":"blocking","process_now":false}` | 201，`{"objection":{"id":"C-EQ-1-O1","fid":"F-001","level":"blocking"},"reverify_started":false}` |
| POST R/reverify | 无；首次 Verify 未完成时 409 | `{"ok":true}` |
| POST R/resume | 无 | `{"ok":true}` |
| POST R/stop、POST R/cancel | 无 | `{"ok":true,"jobs":["r1/chat-812"]}` |
| GET R/tasks | 无 | `{"tasks":[{"id":"T-001","kind":"analysis","owner":"equity","status":"done","review":{"status":"passed","task":"T-002","findings":[]}}]}` |
| GET R/decisions | 无 | `{"decisions":[{"id":"D-001","kind":"tasks","by":"你","text":"已批准：复算","refs":["T-001"]}]}` |
| GET R/findings | 无 | `{"findings":[{"fid":"F-001","id":"C-EQ-1-O1","claim_id":"C-EQ-1","by_role":"reviewer","level":"blocking","status":"answered"}],"open":{"blocking":1,"advisory":0}}` |
| POST R/feedback | `{"task":"T-001","value":1,"note":"证据清楚"}`，也可用 `seq` | 201，`{"ok":true}` |
| POST R/chat | `{"text":"解释一下折现率","channel":"research","to":["equity"],"mode":"brief"}` | 202，`{"seq":812,"routed_to":["equity"]}` |
| POST R/chat/to-tasks | `{"channel":"research"}` | 202，`{"ok":true}`，提案编号在后续 task 事件的 tasks 数组 |
| POST R/tasks | `{"title":"复算","owner":"equity","kind":"compute","detail":"按 11% 重算","approve":false}` | 201，`{"id":"T-001","kind":"compute","origin":"user","status":"proposed","owner":"equity"}` |
| POST R/tasks/{tid}/approve | 无 | 202，`{"id":"T-001","status":"queued"}` |
| POST R/tasks/{tid}/reject | 无 | 200，`{"id":"T-001","status":"rejected"}` |
| POST R/tasks/{tid}/review | 无；只接受复核失败或被停止的已完成任务，否则 409 | 202，`{"id":"T-001","review":{"status":"pending","task":"T-003"}}` |
| POST R/revise | `{"note":"纳入已复核的折现率分析"}` | 202，`{"ok":true}`；当前运行未完成时返回 409 |
| GET R/report.json、R/report.html、R/report.pdf | 无 | 对应的报告 JSON、HTML 或 PDF；缺失时返回 404 |

一次聊天的用户消息、输入状态和回复示例。三个事件均在用户发言的频道内。

```json
[
  {"seq":812,"who":"user","kind":"user_msg","text":"折现率是多少？","channel":"committee","to":["equity"],"mode":"brief"},
  {"seq":813,"who":"equity~chat812","kind":"working","text":"股票研究专家正在回答","channel":"committee","role":"equity","reply_to":812,"mode":"brief"},
  {"seq":814,"who":"equity~chat812","kind":"chat","text":"示例假设为 11%[推断]。","channel":"committee","reply_to":812,"mode":"brief","role":"equity","model":"Claude Opus 5.5","vendor":"claude","suggested_tasks":[],"task":null}
]
```

执行端从任务工作目录读取 `../../ground`，使用配置的 `ta_python`。脚本和两份结果保存在 `work/T-xxx/`。分析任务与其复核任务各占一行。前者写入带任务号的结论，后者只能对这些结论提出异议。完成后从父任务的 `review.task` 找复核行，从 `review.findings` 找异议。执行期间可持续订阅事件，也可重新读取台账。

### 今日、总助理、绩效与资料库

| 方法与路径 | 请求示例 | 响应示例 |
|---|---|---|
| GET /today | 无 | `{"date":"2026-12-12","items":[]}` |
| POST /today | `{"text":"阅读财报","tag":"资料"}` | 201，`{"date":"2026-12-12","items":[{"id":"a1","text":"阅读财报","tag":"资料","done":false,"created":"2026-12-12T09:00:00+09:00"}]}` |
| PATCH /today/{id} | `{"done":true}` | `{"date":"2026-12-12","items":[{"id":"a1","done":true}]}` |
| DELETE /today/{id} | 无 | `{"date":"2026-12-12","items":[]}` |
| POST /today/clear | 无 | `{"date":"2026-12-12","items":[]}`，返回剩余事项 |
| POST /commander | `{"text":"今天先看什么？"}` | 202，`{"id":2}`，id 属于待生成的回复 |
| GET /commander | 可选 `?after=1` | `{"messages":[{"id":2,"role":"commander","text":"先看今日清单。","t":"2026-12-12T09:00:00+09:00","status":"done","model":"Claude Opus 5.5","actions":[{"type":"add_today","label":"加入清单","text":"读财报"}]}],"holder":{"id":"commander","holder":"claude_opus"}}` |
| DELETE /commander | 无 | `{"ok":true}`，旧对话归入 `data/commander-archive/` |
| GET /performance | `?project=p-aaa&days=30` | `{"window_days":30,"project":"p-aaa","objectives":[{"title":"每个数字可追溯","items":[{"label":"算式复算一致","value":1.0}]}],"positions":[{"id":"equity","vendor":"claude","done":3,"first_pass":1.0,"standing":"strong"}],"track_record":[{"run":"r1","days":21,"ret":0.08,"bench_ret":0.02,"excess":0.06,"verdict":"hit"}],"recognition":[{"role":"challenger","vendor":"gpt","project_name":"示例","fid":"F-001","text":"遗漏融资成本"}]}` |
| GET /repository | `?q=折现率&project=p-aaa` | `{"reports":[],"sources":[{"run":"r1","project":"p-aaa","project_name":"示例","sid":"S1","title":"估值明细","kind":"计算","origin":"执行端 · Codex","as_of":"2026-12-12","url":null}],"total_sources":1}` |

总助理动作支持 `start_run(symbol, project?, question?)`、`open_project(project)`、`open_run(run)`、`approve_gate(run)`、`add_today(text, tag?)`。每个动作含 `type` 和中文 `label`，用户点击后由界面执行。回复会原地从 thinking 更新为 done 或 error。轮询时将 after 保持在待生成消息之前，直到读到它的终态。

## 停止与恢复

- 主流程的进程所有者是运行编号。聊天、任务、整理讨论、修订、再复核分别使用 `r1/chat-812`、`r1/task-T-001`、`r1/to-tasks-research`、`r1/revise`、`r1/reverify`。总助理使用 `@commander/2`。
- 停止 queued、running、paused 的运行会写入 stopped 和「已被你停止」，同时停止所属后台工作。对其他状态调用 stop 会保留状态，发出「已停止进行中的对话和任务」。下一次讨论可使用新所有者正常启动。
- 停止全部会列出涉及的运行和工作编号。Windows CLI、计算脚本及报告渲染使用无窗口进程。在 Windows 上，每个子进程放进一个作业对象（Job Object）：停止时终止整个作业，连子进程在停止那一刻才启动的辅助进程也一并结束（taskkill /T 会漏掉这些，实测 Codex 的 node_repl 就曾这样残留，并占住输出管道，让后台工作永远等下去）。作业句柄在调用结束时关闭，残留进程随之结束；其他系统用进程组。等待输出每秒检查一次停止状态；子进程已退出但管道仍被占用超过 5 秒，就清理残留进程后收尾。纯 HTTP 在途请求受原有超时约束；工作在返回后再次检查取消状态，迟到回复不会提交为成功。
- 输入状态出现后，界面按同一 who 的 chat 或 error 清除。服务重启也会结清遗留的输入状态。主流程中断后可调用 resume，已保存的角色产出可复用。
- 逐阶段确认的闸门不占研究线程：`gate()` 写入 paused 后抛出 `Paused` 结束本次执行，`/advance` 记下批准并重新排队。服务重启只把 running、queued 标为中断，paused 保持原样。停止或中断后 resume 时，`execute()` 发现最后完成的阶段没有批准，就回到那道闸门，不往下跑。
- 服务重启时，运行本身已不在进行的流水线任务（例如修订报告产生的 `portfolio_manager~revisionN`）也标为 stopped；复核任务停止或失败时，被复核任务的 `review.status` 改为 stopped 或 failed，可调用 `tasks/{tid}/review` 重新复核。

## 离线验证

从仓库根目录使用项目虚拟环境，执行：

```powershell
.venv\Scripts\python.exe -m pyflakes desk clients tests
.venv\Scripts\python.exe -m compileall -q desk clients tests
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试把配置、DATA、运行和模型都替换为临时夹具。迁移测试保存原事件字节，二次迁移及克隆后比对源文件；进程测试使用真实休眠的 Python 子进程。接口测试直接调用 FastAPI 路由函数，并逐一检查认证依赖。行情、模型、报告渲染和 HTTP 都有离线替身。

## 决定与不确定之处

- 岗位优先级是项目、组织、配置。备选只取有效担任者的同厂商来源；预检只检查尚需运行的阶段。工程岗位执行计算还须具备 Codex 的 workspace-write 配置；这个配置只用于批准的计算任务（`complete(write=True)`），聊天、流水线和复核里的 Codex 调用一律 `-s read-only`。缺少可用来源时，主流程进入 blocked，后台工作记录中文错误。
- 历史数据缺失的字段按现存证据补建。合并讨论任务时读取已完成且已有复核结论的任务，包括被提出异议的任务，并同时提供未解决异议，由组合经理说明取舍。渲染中断后，以相同备注重试会复用已保存的修订输出。
- 空收件人使用频道牵头人。显式点名的深度讨论由首个收件人主持，随后让其余收件人及最多两名追加岗位作答，再由主持人总结。全员广播优先采用简短模式，每个广播最多四路并发；全员频道的广播不包括执行端和总助理。
- 整理讨论按频道记录上次成功整理的消息序号。没有新消息或重复审批会收到 409。用户直接创建并立即批准的任务也会产生决定。聊天回复本身只进入事件流。
- 工作归属和计数器锁在单个服务进程内生效。服务默认使用单 worker。请避免在另一个进程同时执行迁移、克隆或写入同一个项目。
- 当日清单按服务器本地日期切换，新的一天带上前一天没做完的事项，做完的不再出现。总助理清空对话后继续递增编号，旧请求不能把回复写入新会话。
- 行情以 Ground 使用的市场基准及复权日线为准。缓存寿命 30 分钟，每批查询合计最多等待 2 秒。缓存缺失且新行情尚未返回时，触发价仍展示，最新价为空、hit 为 false。入场和止损都使用收盘价小于或等于目标价。最新有方案的研究版本提供触发价。
- 收件箱将同一运行的待批准任务合为一项，复核返工和触发价分别按任务、价位计数。项目计数和全局计数复用同一逻辑。两次 HTTP 请求之间若价格或任务变化，数值可能随之更新。
- 绩效窗口含今天，按运行创建日纳入研究；反馈也按反馈日过滤。收益用小数，交易天数只数分析日期之后有收盘数据的日期，基准按相应交易日期对齐。20 日内或缺少可比行情时为 too_early。比率分母为零时返回 null。历史异议缺少裁决时间时，以异议时间近似；历史缺少提出者厂商时使用同岗位的已完成任务记录。
- 资料库的 total_sources 是匹配总数，正文参与检索，最多返回 200 个来源。报告链接指向需认证的本地 API。报告和来源均保留项目名。
- 实际 Codex 缓存可能把周窗口放在 primary，因此优先识别 window_minutes，缺失时采用 primary/secondary 的默认含义。Claude 额度取实际 CLI 事件，可缺失。已用本机 Claude Code 2.1.345 的帮助检查工具白名单参数；没有调用真实模型、联网取行情、执行完整研究或生成真实 PDF。模型权限、账号额度和真实执行端产物仍取决于部署环境。

## 审查与实测后的修改

第二批代码由 Claude 逐个模块审查，并在沙盒项目里用真实模型实测（克隆 600036 的研究，岗位换成 GPT）。改动如下：

- **复核不再因格式问题失败**：复核员的结论标签和异议列表不一致时，以能对应到本任务结论的异议为准：有就判“有异议”并写入台账，其余意见写进复核说明，不再让整个复核任务报错。
- **脱敏不误伤正文**：通用规则只隐藏同时含大写、小写和数字的 32 位以上串，以及 32 位以上的十六进制串；长网址、长单词保留。`sk-`、`rd_`、Bearer、x-api-key 照旧隐藏。
- **算式复算**：只去掉千分位逗号，`round(x, 2)`、`max(a, b)` 这类函数参数的逗号保留。实测中复核员把三条“语法错误”判为误报，原因就在这里。
- **迁移顺序**：v1 修订过的研究，原决策（`portfolio_manager_v1`）现在先编号，修订排在裁决之后，阶段记为核验；起止时间取各自的事件。已迁移的 600036 台账已就地修复（原文件有备份）。
- **沙盒不计入统计**：“全部覆盖”的绩效不含沙盒项目和克隆样例；克隆样例不重复发价格触发提醒。单独查看某个项目时照常统计。
- **收件箱**：阶段批准的标题用中文阶段名，并提示可以先改规格卡。
- **进程清理**：见“停止与恢复”，Windows 作业对象。
- **静态文件**：显式注册 `.js`、`.css` 的 MIME 类型，避免某些 Windows 注册表把脚本标成 text/plain，导致浏览器拒绝加载模块。

新增测试 `tests/test_procs.py`（停止时结束子进程启动的进程，以及子进程结束后不再被残留进程卡住），以及复核、脱敏、算式、迁移顺序的用例。

## 界面走查后的修改

在一个独立的测试实例里（单独端口、复制的数据和测试令牌，不碰真实令牌）逐页走查了界面，并核对了 PDF。改动如下：

- **PDF 整体被缩小**：`md()` 用正则给 7 列以上的表加 `wide` 类（单元格不换行），正则会越过表尾去数后面表格的表头，3 列的“依据与口径”表被误判成宽表，宽 860px，超过 A4 版心（178mm，约 673px）。Edge 打印时为放下这张表，把整份报告缩到 78%：正文 9.6pt 实际只有 7.5pt。现在逐表数表头列数；另在报告末尾加一段脚本，打印前若有表格最窄也放不下版心，只缩放那一张表。600036 报告重建后正文回到 9.6pt，页数从 32 变为 52。
- **交易方案图的说明被截断**：图右侧的价位说明按 16 个字截取，但那一栏只有 104px。现在按宽度折成最多两行，放不下以省略号结尾；几个价位靠得很近时，标签依次排开，不重叠、不出图。
- **报告里只运行自己的脚本**：报告 HTML 带 CSP，只按哈希放行上面那段脚本；界面里的报告框加了沙箱，读不到应用页面和令牌。来源链接只对 http(s) 生成，并在新标签页打开；`javascript:` 之类的地址只显示为文字。界面的来源查看器和资料库同样处理。
- **资料库搜正文**：报告此前只按标题匹配，现在也搜报告正文（按文件修改时间缓存纯文本），并给出带高亮的摘录。
- **来源标题**：v1 时期的网络来源标题里带着检索员自己的编号（如 S10 的标题写着 [S11]），显示时去掉；报告附录的说明不再写死“Astra 检索”。
- **界面**：任务板按自身宽度排 4 列或 2×2（容器查询），卡片编号和标签不再从中间断开；主区域预留滚动条位置，内容变长时布局不跳；团队结构恢复样式（原先容器缺少 `team` 类）；停止记录改为“某岗位的回答已被你停止”的灰色提示；批准任务不再重复显示两行；运行标签不再显示 `undefined`；模型来源卡片不再把启用方法写两遍；总助理的状态行和输入框不再错位、不出滚动条；1280px 宽度下顶栏的面包屑不再被截断；结论里的“计算”标记不再折行。

旧报告备份在 `backups/20261212-report-rebuild/`（含原 PDF、HTML 和 run.json）。

## 在界面里填写 API 密钥

用户有 DeepSeek 密钥却没有地方填：API 来源只读环境变量，“组织”页只写着“设置环境变量后重启服务”。连接对话框又写着“API 令牌”，容易把模型密钥贴进去。改动如下（后端由 Codex 按书面约定实现，Claude 审查、修改和实测；界面由 Claude 实现）：

- **`desk/keystore.py`**：按环境变量名保存密钥，文件 `data/model_keys.json`。Windows 下用 DPAPI 绑定当前 Windows 用户加密，其他系统只编码并把文件设为 600。原子写入；解密结果按文件修改时间缓存。界面填写的优先，其次是同名环境变量。粘贴时去掉首尾空白和零宽字符；有空格、中文、`rd_` 开头或长度不对的都拒绝，并说明原因。
- **不进子进程**：保存的密钥不放进 `os.environ`，执行端（Codex）运行的代码和数据脚本都读不到。
- **API**：`PUT/DELETE /api/providers/{id}/key`，`POST /api/providers/{id}/test`。响应只有是否已设置、来源（界面或环境变量）和结尾 4 位（密钥不足 16 位时不给）。测试请求厂商的 `/models`，不生成内容；能分辨密钥无效、模型名已下线和网络不通。
- **DeepSeek 模型**：DeepSeek 在 2026-07-24 停用了 `deepseek-chat` / `deepseek-reasoner`。来源 `deepseek` 改为 `deepseek-flash`（V4.1 Flash），新增 `deepseek_pro`（`deepseek-v4-pro`）。地址改为 `https://api.deepseek.com`，两者共用 `DEEPSEEK_API_KEY`。DeepSeek 默认开启思考模式，正文仍在 `content`；只返回思考、没有正文时会明确报错。来源可选 `reasoning`，作为 `reasoning_effort` 发送。
- **界面**：“组织 → 模型来源”的 API 来源卡片可以填写、更换、删除、测试密钥；保存后自动测试所有共用这把密钥的来源。输入框是密码框，关闭对话框时清空。
- **审查后 Claude 的两处修改**：（1）密钥文件损坏时，原来保存会直接报错，界面里就再也填不进密钥；现在把坏文件改名为 `model_keys.unreadable-<时间>.json` 留着，再新建一个。（2）原来“可用”只表示有密钥：密钥填错了，测试已经报 401，来源仍显示可用，岗位照样会选它。现在测试证明密钥无效时，共用这把密钥的来源都标成不可用；模型名已下线时，只标那一个来源。标记显示原因，换密钥或重新测试通过后清除，只存在内存里。网络错误不改变标记。
- **实测**：在独立测试实例里，用本机的 DeepSeek 替身（只认一把测试用假密钥，地址 127.0.0.1）走完了整个流程：填错密钥看到 401，重载后仍显示未通过测试，换成正确密钥后两个模型都通过，再删除。还核对了几点：落盘是 DPAPI 密文；`/api/org` 和各种错误响应里都没有密钥；另一个进程能解密并成功调用；`os.environ` 里没有密钥。
- **连接对话框**：改叫“访问令牌”，并说明模型密钥在哪里填；先向服务验证再保存，令牌不对时直接说明；贴进 `sk-` 开头的模型密钥会提示放错了地方，并清空输入框。另外修了回车：原来表单是 `method="dialog"`，按回车会关掉对话框却什么也不保存。

## 在界面里填写 Claude 登录令牌

原来的提示是“运行 claude setup-token，把令牌设为环境变量 CLAUDE_CODE_OAUTH_TOKEN 后重启服务”，实际做不到，有两个原因。（1）研究台用的是 Claude 桌面版自带的 `claude.exe`，它不在 PATH 里，用户在终端敲 `claude` 会提示找不到命令。（2）服务由 Claude 桌面版启动，继承的是桌面版启动时的环境变量；新设的用户环境变量只有完全退出并重新打开桌面版才生效，只重启服务没用。改动全部由 Claude 完成：

- **后端**：`Provider.secret` 标出可以在界面里填秘密的来源（`openai_compat`、`anthropic_api`、`claude_cli`）；`claude_cli` 的 `key_env` 固定为 `CLAUDE_CODE_OAUTH_TOKEN`，复用 keystore 和密钥接口。探测时，有保存的令牌或环境变量就算可用，否则仍看 `claude auth status`。调用时只把令牌放进 claude 子进程的 `env`，不进 `os.environ`，所以 Codex、数据脚本和 Edge 都拿不到。`describe()` 带 `key_kind`（`key`/`token`）和 `setup`（带完整路径的 `setup-token` 命令）。Codex 和 Gemini 来源仍是 422。
- **测试令牌**：CLI 没有免费的验证办法，所以让该来源的模型回复一个词（超时 180 秒），用掉极少额度。Claude 的失败信息在 stream-json 的 `result` 事件里（`is_error`），不在 stderr 上；现在会读出来，令牌被拒时显示 Claude 的原话，例如“令牌无效或已过期：Invalid API key · Please run /login”，并把五个 Claude 智能体来源都标成未通过测试。保存或删除令牌时，清掉 claude_cli 按程序缓存的可用性。
- **界面**：Claude 智能体卡片显示“填写令牌”。对话框分两步：带“复制”按钮的命令，然后粘贴令牌。保存后只测试被点的那张卡片，不像 API 密钥那样测试所有共用来源，因为这里每次测试都是一次真实调用。删除前的确认会列出受影响的五个来源。另外两处顺手的修复：点“测试”后同步刷新侧栏的可用数；“＋ 同厂商备选”下拉框给不可用的来源加上“（不可用）”，和担任者下拉框一致。
- **订阅不含的模型**：用户的令牌测试 Fable 5.2 时，Claude 回复 "Fable 5.2 requires usage credits"。登录本身没问题，但这个模型要另外购买用量额度，原来的测试却仍把它显示为可用。现在这类回复只把该来源标成未通过测试，并用中文说明可以开通用量额度，或把岗位换成别的 Claude 模型。"usage limit reached" 这类额度暂时用完的回复只显示说明，不做标记。由 `test_claude_model_outside_subscription` 覆盖。
- **实测**：在独立测试实例里，五个 Claude 来源都指向本机的 claude 替身（只认一个假令牌，不联网）。走完了整个流程：填错令牌，五个来源一起变成未通过测试；重启服务后再测，仍是同样的提示；换成正确令牌后都变成可用（9/15）；删除后都回到未接上。还核对了几点：另一个进程里，令牌只出现在 claude 子进程的环境变量里，`os.environ` 里没有；落盘是 DPAPI 密文；`/api/org` 里没有令牌；给 Codex 来源填密钥返回 422。单元测试 `test_claude_login_token` 覆盖同样的路径。
## GPT 升级到 6.3，额度面板跟随检测

- **GPT-6.3-Astra**：用户把 Codex CLI 升级到 0.177.3 后，`codex debug models` 列出了 `gpt-6.3-astra`（"Our most capable and intuitive model"）。旧版 0.174.0 用这个模型会被拒绝。没有 6.3 版的 Sol。复核员（`gpt_astra`）、联网来源（`gpt_astra_web`）、执行端（`codex_engineer`）和 OpenAI API 来源（`openai_api`，目录标注 `supported_in_api`）都改用 `gpt-6.3-astra`；挑战者（`gpt_sol`）仍用 `gpt-6.2-sol`。来源 id 没变，`data/org.json` 和项目覆盖不受影响。三个 CLI 来源都经研究台自己的调用路径实测通过，各约 8 秒。注意：`~/.codex/models_cache.json` 可能仍是 `client_version 0.174.0` 写的，因为升级前启动的 Codex app-server（Codex 插件的）还在运行、还在刷新它。要看新版 CLI 实际提供哪些模型，应当用 `codex debug models`。
- **额度面板**：原来面板只在启动时加载，之后每 60 秒刷新一次；“重新检测”和密钥/令牌操作都不刷新它。面板也不显示厂商有没有接上，Claude 接上前后看起来完全一样。现在“重新检测”、保存/测试/删除密钥或令牌之后，会同时刷新侧栏的可用数和额度面板。每个厂商名旁边显示“可用”或“未接上”，这个状态取自每 8 秒轮询一次的 `/api/hub`，所以总是和来源列表一致。没接上的厂商只显示一行；接上了但厂商不提供额度的，写“厂商不提供额度信息”；Claude 的额度要等它回复过一次才有（来自回复里的 rate_limit_event，只存在内存里），在那之前写“Claude 回复一次后显示”。数据来源后面标出更新时间。

## 架构复查后的修改（2026-12-12）

用 Codex（GPT-6.3-Astra，xhigh，只读沙箱，代码副本不含 data 和 runs）做了一次架构审查，原文在 `docs/astra-review-2026-12-12.md`；Claude 逐条对照代码核实，并做了自己的审查。结论、取舍和未改的项目见 `docs/architecture-review-2026-12-12.md`。改动要点：

- **定稿路径**：`/reverify`、提异议后的自动再复核、resume 中的再复核，都要求首次 Verify 已完成。作者没回应的异议也交给复核员裁决（回应记为“未回应”），复核员漏裁的阻断异议写入 warnings。每次定稿渲染前都走 `prepare_final()`：重算机器核验统计、覆盖率和复核独立性。独立性要求复核员和挑战者都与作者不同厂商，作者包括核验期间写回应和修订决策的岗位。
- **修订编号**：`pipeline.next_round()` 在 `~revision`、`~ruling`、`~resp` 三类产出里统一取号，手动修订和再复核不会再复用对方的旧决策。`pending_room_revision` 只在备注、已复核任务、未解决异议都相同时才复用编号（存输入的哈希）。
- **结论与来源**：结论编号按已用最大号续编，空结论不占号；指向不存在结论的异议仍挂在最终决策上，并在正文前标明原指向。文本来源按正文去重，同名的两条网页事实各有编号。`Ground.save()` 遇到同名文件内容不同时另存 `name-2.md` 并登记新来源，`Pipeline.ids()` 取每个名字的最新一份；Build 按估值设定重算同业指标时，Ideas 阶段引用的旧编号仍指向旧数据。讨论任务的结论（带 `task`）不进 `outputs_block()`，只经复核后由 `room.revise()` 进入决策。数字识别不再跳过紧跟中文的数字（“增长12.5%”）。
- **权限与密钥**：`procs.run()` 默认用 `child_env()`：去掉固定的模型密钥名和每个来源的 `api_key_env`。各 CLI 用 `Provider.child_env()` 只保留自己的。`Run.warn()` 先脱敏。
- **健壮性**：`events()` 跳过被截断的行，`event()` 在残行后另起一行；`recover()`、`projects.migrate()` 单个运行出错只记日志。`get_run()` 只接受与 run.json 完全一致的编号（Windows 上大小写不同的编号会打开同一目录、拿到另一把锁）。模型两次都不给合法 JSON 时先换同厂商备选，都不行才失败。报告 PDF 被阅读器占用时另存为带时间的文件名并写入 warnings，不让已完成的研究失败。行情刷新失败后 5 分钟内不再重试。
- **报告**：模型写的来源日期、裁决、结论标签和重要性、估值行来源一律转义；CSP 加 `default-src 'none'`，只放行内联样式和那段打印脚本，正文里的远程图片不会被加载。
- **界面**：闸门批准带上页面显示的阶段（总助理的批准卡在生成时记下当时的闸门）；切换运行或标签时，迟到的响应不再写进新页面；规格卡里已改的内容和光标在后台刷新后保留；任务卡显示“复核失败/复核已停止”并可重新复核。

测试从 59 个增加到 72 个，覆盖以上每一项。

## 执行端沙盒、初稿闸门和输出校验（2026-12-12 晚）

- `desk/sandbox.py`：研究台的 Codex 调用一律 `--ignore-user-config --ignore-rules -c approval_policy="never"`，再加一份用 `-c permissions.<名>={…}` 内联给出的权限配置和 `-c default_permissions=…`，不再用 `-s`（`-s` 会让权限配置失效）。Windows 上加 `-c windows.sandbox="mxc"`；执行端联网时加 `--enable network_proxy`，域名白名单写在配置里。
  - 读：白名单目录，由 `python_roots()` 从 `ta_python` 的 `pyvenv.cfg`、`.pth` 和可编辑安装的 `MAPPING` 推出来。
  - 写：执行端只写任务目录；`TEMP`、`TMP` 和 `MPLCONFIGDIR` 指到任务目录下的 `.tmp`，调用结束后删除。
  - 命令的环境变量：`shell_environment_policy.inherit="core"`，只带 Codex 的核心变量，再加 Python 的 UTF-8 设置。
  - 参数经过 npm 的 `codex.cmd`，也就是要先过 cmd.exe，所以路径里不能有 `"&|<>^%!`，有就报配置错误。
- `sandbox.check(kind, cfg, binary)`：用 `codex sandbox --permission-profile` 跑 `ta_python -I check.py`，看四件事：读 `data/sandbox_canary.txt` 被拒（这个文件不含机密）、写任务目录以外被拒、写任务目录成功、直连 1.1.1.1:443 被拦截；联网时还要看到代理变量。
  - 结果缓存 30 分钟，同一份配置只探测一次（带锁）；`refresh_all()` 会重跑。
  - 执行端检查不通过：`ProviderError("执行端沙盒不可用…")`，不运行计算。
  - 只读调用检查不通过：退回 `-s read-only`，仍然不加载用户配置。
  - `describe()["sandbox"]` 给组织页显示用。
- `pipeline.blocking_open / publish / held_text / settle_claims`：
  - 报告只在阻断异议（`ledger.findings` 里 level=blocking、状态 open 或 answered）全部有裁决时定稿，否则 `final=False`，并写 `report_hold={"blocking": [...], "since": …}`。
  - `report/build.py` 读它：封面写“初稿（N 条阻断异议未裁决）”，附录 B 照常列出核验记录并点名这几条。
  - `room.rule()` 是你的裁决，`ruled_by="你"`，`ruling_note` 以“投委会主席”开头；`room.finalize()` 用 `/revise` 这个作业键，和修订、重新复核互斥。
- `desk/outputs.py`：规格是一个小的声明式结构（`T/S/E/N/L/D`）。
  - 问题分三级：`FATAL`、`RETRY` 和 `SOFT`。修正请求最多一次。修正后仍有 `FATAL` 才换备选；如果修正反而改坏了一份原本可用的回答，就保留第一次的回答。
  - `Pipeline.call(..., expect=[异议 id])` 让回应和裁决核对覆盖范围。
  - 房间任务分析通过 `model_jobs.ask(..., schema="task")` 校验。

## 执行端可以由任何模型担任（2026-12-12 晚）

- 沙盒管的是代码，不是模型。`Provider.runs_code`（Codex 且 `sandbox = "workspace-write"`）为真时，跟以前一样由 Codex 自己写代码、自己在沙盒里运行。其他担任者由 `model_jobs.ask(compute=True)` 交给 `engineer.run()` 处理：
  - 模型只返回 `### 文件名` 加代码块，最后一行写 `RUN 脚本名`；研究台写入文件后，用 `sandbox.command()` 运行 `ta_python -X utf8 -B -I 脚本`；
  - 运行输出和当前代码交回给模型，最多 `ROUNDS = 6` 轮；`result.json` 和 `result.md` 必须由这一轮的运行写出（按修改时间判断），且可读；
  - 每轮的情况记在 `run_log.md`。
- `sandbox.command()` 是自检和这个运行器共用的同一条 `codex sandbox` 命令，带 `shell_environment_policy.inherit="core"`。`codex sandbox` 不调用模型：Codex 没登录（`CODEX_HOME` 为空目录）时也能运行，已实测。
- 研究台在沙盒外做的事都有检查：
  - 写：只写模型给出的普通文件名（`NAME` 正则，不能是 Windows 保留设备名、结果文件或 `run_log.md`）。写之前先删掉该名字上已有的东西（删掉的是链接本身，不是它指向的文件），再用 `O_EXCL` 新建。
  - 读：用 `read_plain` / `is_plain` 读结果，要求是任务目录里的普通文件（`S_ISREG`、`st_nlink == 1`、解析后的路径仍在任务目录），并对已打开的句柄再核一次。`room._execute` 对 Codex 执行端的产物也用同样的检查。
- MXC 下实测：
  - 建指向 `data/` 里文件的硬链接被拒（拒绝访问），建符号链接被拒（没有权限），建指向 `data/` 的目录联接失败；
  - 带 `CREATE_BREAKAWAY_FROM_JOB` 启动的子进程，在运行结束后也被一并结束；
  - 自检新增“链接”一项。
- 设置：`[engineer]`（`network`、`allowed_domains`、`read_paths`）由 `sandbox.engineer_settings()` 读取。Codex 执行端来源自己写的同名键仍然优先（旧配置）。两条路径的设置相同时，自检只跑一次。
- `procs.child_env()` 另外按名字过滤：名字里带 TOKEN、SECRET、PASSW、CREDENTIAL、API_KEY 等字样的变量，除非调用方点名保留，否则一律不传给子进程。起因是从桌面应用启动的服务环境里有一个会话令牌，以前会传给数据脚本、渲染器和模型 CLI。
- 实测：`gpt_astra`（不可写的 Codex 来源，所以走这个运行器）完成了一个真实计算任务，第 1 轮就成功。它读 `../../ground/`，在沙盒里经代理用 yfinance 取 600036.SS 的行情，交出 `result.json` 和 `result.md`，用时约 2 分钟。

## 思考强度按岗位设置（2026-12-12 晚）

- `providers.LEVELS = low, medium, high, xhigh, max`。`Provider.effort_map` 把岗位要的档位换成这个来源实际有的档位，`efforts` 是它有的档位，`effort_for(level)` 做换算：
  - Claude 智能体：`--effort`。不传时，Claude Code 会用你自己的设置。
  - Claude API：`output_config.effort`。不传时，Opus 5.5 按 medium。
  - Codex：`-c model_reasoning_effort`。不传时，按来源的 `reasoning`，再没有就按 high。
  - OpenAI 兼容接口：`reasoning_effort`。DeepSeek 用它自己的换算：medium 和 xhigh 都按 high。
  - Gemini 和通义千问：不传。
  - 来源配置里可以写 `efforts = [...]`，列出它支持的档位，岗位要的档位换成不低于它的最近一档；写 `[]` 就关掉这个设置。
- 档位存在 `data/org.json` 的岗位条目里（`effort`），默认 high（`org.DEFAULT_EFFORT`）。`org.update` 只改担任者和备份，不动这一项（`_save` 合并写入）。接口：`PUT /api/org/{position}/effort`。
- 调用都带上岗位的档位：`model_jobs.ask`（含格式修正和执行端的 `engineer.run`），以及 `pipeline.call` 的两次调用。不是替岗位做的调用（比如“测试”按钮）不传档位，用来源自己的默认。
- Claude API 在 xhigh 和 max 时，`max_tokens` 默认 32000。`stop_reason == "max_tokens"`（兼容接口是 `finish_reason == "length"`）时，这次调用算失败，交给备份。
- 实测：
  - Claude CLI 2.1.345 只认这五档，别的值会被忽略并给出警告。
  - DeepSeek 的文档写明有 none、low、high、max，medium 和 xhigh 按 high 处理。
  - `gpt_astra` 在 max 和 low 两档下都正常回复。
- UI：岗位卡片上有“思考强度”下拉框，只列担任者有的档位。担任者没有岗位设的那一档时，卡片上写明实际按哪一档运行。

### 后续：各家自己的档位名、Codex 的 Ultra、独立的“模型来源”页（2026-12-12 晚）

- `LEVELS` 加上 `ultra`，只有 Codex 有（`_FIVE` 把它换算成 max）。`Provider.effort_names` 用各家自己的叫法：
  - Claude：Low / Medium / High / Extra / Max，和 Claude 应用的菜单一样（Extra 就是 API 和命令行里的 xhigh）；
  - GPT：轻度 / 中 / 高 / 极高 / 最高 / Ultra。“极高”是 OpenAI 中文文档里 Extra high 的叫法，“轻度”按你的说法，其余是推断；
  - DeepSeek：它 API 的取值。
  - 改叫法只动 `providers.EFFORT_NAMES`。岗位卡片的下拉框和提示都用它（`position()` 里的 `effort_names`）。
- 实测 `codex exec -c model_reasoning_effort="ultra"` 在研究台的只读沙盒里能正常回复。Codex CLI 自己的档位名是 Low、Medium、High、XHigh、Max、Ultra、Persistent（从二进制里查到），Persistent 不适合单次调用，没有放进来。
- Codex 和 Gemini 用它们自己 CLI 的登录，研究台不保存它们的凭据，所以没有“更换”“删除”。新增 `Provider.check_login()`：让模型在最低档回复一个词。`POST /api/providers/{id}/test` 对这两种来源调用它，对其他来源照旧调用 `check_key()`。
  - `test_keystore` 原来断言 Codex 的测试返回 422，改动后它真调用了一次 Codex。现在改成打桩，测试不会再碰真模型。
- UI：模型来源从“组织”页移到单独的 `#/sources` 页（侧栏“组织”下面一项，图标 `I.plug`）。密钥相关操作和“重新检测”做完后，重新渲染所在的那一页（`rerender()`）。

## 研究台专用的 CLI 登录：智能体接入层第一阶段（2026-12-13）

参照 T3 Code 和 Orca 的做法，研究台不再借用你自己的 Claude Code 和 Codex 登录，也不再收 `claude setup-token` 令牌。改由 CLI 自己登录到研究台的文件夹，研究台只问状态、开登录窗口、跑退出命令，不碰凭据。

- **`desk/agents.py`（新）**：
  - 文件夹：`data/agents/claude` 作为 `CLAUDE_CONFIG_DIR`，`data/agents/codex` 作为 `CODEX_HOME`，第一次用时建立。Codex 的文件夹里写一个 `config.toml`，只有 `cli_auth_credentials_store`。默认 `auto`：能用 Windows 凭据管理器时存在那里，否则存成文件。可以用 `[agents] codex_credentials` 改成 `keyring` 或 `file`。
  - 实测：`codex login`、`logout`、`login status` 和 app-server 都读这个文件（写一个无效值，它们都报配置错误），而它们的 `-c` 已标为弃用，所以只给 `codex exec` 传 `-c cli_auth_credentials_store=...`，因为研究台调用 exec 时加了 `--ignore-user-config`。
  - `env(kind, base)`：在 `procs.child_env()` 的基础上指向研究台的文件夹。`Provider.child_env()`、沙盒自检（`sandbox._probe`）和执行端的运行器（`engineer.execute`）都用它，所以 Codex 的沙盒设置（`.sandbox` 等）也在研究台的文件夹里。实测 MXC 的只读和执行端两项自检在这个文件夹下都通过，各约 4 秒，不需要管理员权限。
  - `status(kind, binary)`：
    - Claude 用 `claude auth status --json`，约 1.7 秒。
    - Codex 用 app-server 的 `initialize` 加 `account/read`，返回邮箱和 ChatGPT 套餐，约 1.7 秒。app-server 只在标准输入开着时回答，所以用新增的 `procs.talk()` 一边写一边读，读到答复就结束进程，进程也放在 job object 里。app-server 不可用时退回 `codex login status`。
    - 结果缓存 5 分钟，同一个 CLI 一次只查一次。登录窗口关闭、退出登录和“重新检测”会清掉缓存（`forget()`）。
    - 清缓存时开始的旧查询不会写回结果（`_GEN`）。“重新检测”只接受在它之后存的结果（`_ORDER` 计数）。不用时间戳比较，因为 Windows 上 `time.monotonic()` 约 16 毫秒才跳一次，测试里就暴露了这个问题。
  - `start_signin(kind, binary)`：用 `CREATE_NEW_CONSOLE` 开一个控制台窗口，运行 `python -m desk.signin <标题> -- <登录命令>`。Claude 的命令是 `claude auth login --claudeai`，Codex 是 `codex login`。窗口尽量脱离服务所在的 job（`CREATE_BREAKAWAY_FROM_JOB`，失败就不脱离），也不放进研究台的 job object，免得关 job 时连 CLI 打开的浏览器一起关掉。每个 CLI 同时只开一个窗口。`signin_state()` 发现窗口关闭时调用 `on_change` 钩子：`providers` 借此清掉这个 CLI 的“未通过测试”标记。
  - `logout(kind, binary)`：运行 CLI 自己的 `auth logout` 或 `logout`，再查一次状态确认。
  - `manual_command()`：一条 PowerShell 命令，在你自己的终端里做同样的登录。用于登录窗口没出现的时候。
- **`desk/signin.py`（新）**：登录窗口里运行的小脚本，只用标准库。它说明登录会保存在哪里，然后运行登录命令。成功后显示“登录完成”，3 秒后关闭；失败时等你按回车，方便看清原因。研究台只看它的退出码。
- **`providers.py`**：
  - `secret` 只剩 API 来源。新增 `managed`，指 `claude_cli` 和 `codex`。
  - `group`：一次测试会连带标记的来源。同一个 CLI 的来源共用一个登录（`login:<kind>`），同一个环境变量的 API 来源共用一把密钥（`key:<env>`）。`_FAILED` 和 `_remember` 都按它来。
  - `available()`：CLI 来源看 `agents.status`。Claude 没有专用登录但有旧令牌时，仍算可用，标“可用（旧令牌）”。
  - `child_env()`：CLI 来源只有 `procs.child_env()` 加上研究台的文件夹，不再保留 `ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`、`OPENAI_API_KEY`、`CODEX_API_KEY`，研究台的调用不会改按 API 计费。旧令牌只在 Claude 没有专用登录时放进 claude 子进程（`legacy_token()`）。
  - `check_login()` 也管 Claude，沿用原来的错误分类：登录无效时整组标记；套餐外的模型（要另买用量额度）只标这一个；额度用完只是暂时的，不标。没登录时直接返回，不调用模型。Codex 的测试证明登录无效时，也整组标记。
  - `describe()` 带 `login`，见上文 v2-design 1.1。去掉了 `key_kind`、`setup` 和 `setup_command()`。
- **接口**：
  - `POST /api/providers/{id}/login`：开登录窗口。已经开着时返回 409。
  - `GET /api/providers/{id}/login`：登录窗口和登录状态。
  - `POST /api/providers/{id}/logout`：有专用登录就退出它；没有就删除保存的旧令牌；令牌来自环境变量时说明删不掉。
  - `PUT /api/providers/{claude}/key` 改为 422，不再收新令牌。`DELETE` 仍可删旧令牌。
  - `/test` 对所有 CLI 来源调用 `check_login()`。
- **界面（模型来源页）**：
  - Claude 和 GPT 组最上面各有一条登录栏（`accountBar`）：状态、套餐、邮箱，以及“登录”或“切换账号”“退出登录”。登录窗口开着时，每 2 秒查一次状态，最多 15 分钟，再次打开页面会接着查；这时也显示在自己 PowerShell 里登录的命令。
  - 退出前确认，有工作正在用这个 CLI 时会提醒。
  - 旧令牌只在登录栏里出现：没有专用登录时显示“正在用旧的登录令牌”；有了专用登录，提示可以删除它。
  - 卡片上只剩“测试”。原来填写令牌的对话框和 `copy-setup` 删掉了。
- **额度面板**：Codex 的额度仍读你自己的 `~/.codex/sessions`，标注改为“来自你自己的 Codex CLI 缓存”。研究台的调用加了 `--ephemeral`，不留会话，所以只有研究台登录的是同一个 ChatGPT 账户时，这些额度才代表研究台的。
- **测试**：新增 `tests/test_agents.py`，8 项：文件夹和环境、Claude 状态解析与缓存、Codex app-server、自己终端里的命令、登录窗口、退出登录、接口、登录窗口脚本。全部打桩，不启动 claude 或 codex：没打桩的进程调用会直接让测试失败。`test_keystore` 里的旧令牌测试改写成“登录之前用旧令牌，登录之后不再用”。`test_backend` 把登录状态打桩成已登录，并检查 Codex 的 `CODEX_HOME`。共 89 项。
- **第二阶段（未做）**：用 Codex app-server 和 Claude 的流式会话做常驻连接，接 ACP，以及从研究台自己的 Codex 登录读额度（`account/rateLimits/read`）。


## Antigravity 接入，替换 Gemini CLI（2026-12-13）

Gemini CLI 从 2026-06-18 起不再服务 Google AI Pro / Ultra 账户的登录，所以 Gemini 改从 Antigravity 的命令行工具接入（agy 1.5.30）。

- **实测的 agy 行为**：
  - `agy -p` 只从参数取提示词，不读标准输入。所以改用 `--input-format stream-json --output-format stream-json`，标准输入写一行 `{"event":"user","message":{"content":"…"}}`。15 万字符的一行也能读。管道下的 print 模式不会卡住（v1.5.30）。
  - 结果在 `result` 事件里：`status`（SUCCESS / ERROR）、`response`、`error`、`conversation_id`、`usage`。一句话的提示词也有约 1.1 万输入 token 的固定开销。
  - 档位写在模型名里：`agy models` 列出 `gemini-4-hydrogen-low` / `medium` / `high` / `xhigh`（这个账户只有 Hydrogen）。模型名不认识时退出码 1，result 里写 “invalid model selection”。
  - 没有指定登录位置的参数。登录在 `~/.gemini/antigravity-unified-session`，和 Antigravity 应用、IDE 共用。把 `USERPROFILE`、`HOME` 指向别的文件夹后，`agy login --status` 报未登录，也读不到原来的登录。所以研究台给 agy 一个自己的家目录 `data/agents/antigravity`。
  - 没登录时调用：标准错误里打出 Google 登录链接，result 的 `error` 是 “authentication failed or timed out”，退出码 1。`agy usage`、`agy models` 报 “Please sign in”。
  - 工具：agy 的智能体自带读写文件、运行命令、浏览器、网页搜索、子智能体等工具。权限规则（`动作(目标)`，动作有 command、read_file、write_file、read_url、mcp、execute_url、download_url、unsandboxed）能拒绝文件和命令，但管不到 `search_web`。只有自定义智能体的 `tools` 列表能去掉它：`tools: []` 时模型说没有搜索工具，只列 `search_web` 时能搜索。`read_url_content` 列进去也用不上（模型说没有这个工具），所以联网卡片只开搜索。写一个不存在的工具名会报 “tool … not found in registry” 并退出。
  - 每次运行都存一段对话：`conversations/<id>.db`（约 470 KB）和 `brain/<id>/`，外加 `log/cli-*.log`（约 18 KB）和 `implicit/*.pb`；`conversation_summaries.db` 每次长约 3 KB。没有不存对话的参数。`agy conversations clean --yes <id…>`（选项要写在 id 前面）只删 .db，留下 brain 文件夹。
- **`desk/agents.py`**：
  - 新 kind `antigravity`：文件夹 `data/agents/antigravity` 作为 agy 的 `USERPROFILE` 和 `HOME`。CLI 名 Antigravity，账户 Google。
  - `home()` 写两个全局智能体定义和一份设置，内容没变就不重写：
    - `.gemini/config/agents/research-desk.md`：`tools: []`；`research-desk-web.md`：只有 `search_web`。两个都是 `mainAgent: true`、`subagent: false`、`commandExecutionPolicy: "off"`；description 加了引号，免得冒号破坏 YAML。
    - `.research-desk/settings.json`：`toolPermission: "strict"`、`allowNonWorkspaceAccess: false`，拒绝七种动作。
    - `agy_args(web)` 给出 `--agent` 和 `--settings`。
  - `status()`：`agy login --status`（约 2 秒，退出码 0 表示已登录，邮箱从输出里取），再带上 `models`（`agy models`，约 6 秒，缓存 30 分钟）。
  - `usage()`：`agy usage --json` 的 `command.data.groups`，缓存 2 分钟，同时只查一次；研究台每次调用后清掉缓存（`usage_changed()`）。
  - `drop_conversation(id)`：调用结束后删这次的 `conversations/<id>.db*` 和 `brain/<id>/`；id 只接受字母、数字和连字符。`prune()`：查登录状态时顺便清掉研究台文件夹里超过一天的对话、brain、日志和 implicit，一小时最多一次。两者都不跟随链接或 junction。
  - `manual_command()`：`$h = $env:USERPROFILE; try { …; & agy login } finally { $env:USERPROFILE = $h }`。不能像另外两个那样 `Remove-Item Env:USERPROFILE`。
  - 登录窗口的环境里加了 `RESEARCH_DESK_LOGIN_DIR` 和 `RESEARCH_DESK_LOGIN_CLI`。`signin.py` 用它们说明登录存在哪里、哪个 CLI 不受影响，不再从 `CLAUDE_CONFIG_DIR`、`CODEX_HOME` 去猜。
- **`providers.py`**：
  - 去掉 `gemini_cli`。`find_agy_bin()`：先看配置的 `bin`，再看 PATH 里的 `agy`，最后是 `%LOCALAPPDATA%\agy\bin\agy.exe`（PATH 是安装器加的，安装前启动的服务看不到）。
  - `_cli()` 的 agy 分支：`--input-format stream-json --output-format stream-json --model <模型>-<档位> --agent research-desk[-web] --settings <文件> --disable-slash-commands`。系统提示和提示词合成一条消息。工作目录是空的临时文件夹，不是登录所在的家目录。解析 `init` 和 `result` 事件；不是 SUCCESS 时用 agy 自己的 `error` 报错，不用标准错误里的登录链接。
  - 档位：low、medium、high、xhigh，max 和 ultra 按 xhigh；岗位没设档位时用 `reasoning`，默认 high。`agy models` 里只有不带档位的模型名时，直接用这个名字。`EFFORT_NAMES["gemini"]` 是 Low / Medium / High / XHigh，Gemini API 卡片也用它。
  - `available()`：已登录，但 `agy models` 里没有这张卡片的模型（任何档位都没有）时，只这张卡片不可用，原因里列出能用的模型。
  - `check_login()`：额度用完（rate limit、quota、RESOURCE_EXHAUSTED、429）时显示“登录有效，但额度暂时用完了”，不做标记，Codex 也这样处理；登录无效时整组标记；agy 说模型无效时只标这一张。`_AUTH` 加了 “not signed in”。
  - `check_key()`：Gemini 的兼容接口把模型列成 `models/<id>`，比较前去掉这个前缀。
  - `gemini_usage()`：给侧栏的额度面板用。
- **`quota.py`**：`gemini_quota()` 取名字或说明里带 Gemini 的那一组（Antigravity 也提供别家模型，各自一组）。`weekly` 窗口放进“本周”，带 hour 或 5h 的放进“5 小时”。`vendors(…, gemini=)` 的来源写“来自研究台的 Antigravity 登录”。界面里 Gemini 没有 5 小时窗口时不显示那一行。
- **配置**：`[providers.gemini]` 换成 `gemini_hydrogen` 和 `gemini_hydrogen_web`（kind `antigravity`）。新增 `gemini_api`：`openai_compat`，`https://generativelanguage.googleapis.com/v1beta/openai`，`GEMINI_API_KEY`，efforts 为 low 到 xhigh。
- **界面**：删掉 Gemini CLI 的 `loginRow`。Antigravity 用通用的登录栏。“模型来源”页的说明相应改了。
- **实测**（用你自己的 agy 登录，在临时文件夹里跑，跑完删掉对话）：研究台写的两个智能体都能被 `agy agents` 识别。按研究台的完整命令行各跑一次：research-desk 回答 “NO-TOOL”（没有工具）；research-desk-web 调用了 search_web，并答对了。
- **测试**：`test_agents.py` 新增 5 项：文件夹与环境、状态、模型与额度、调用、错误与测试按钮、清理。登录窗口、退出登录、接口和登录窗口脚本的测试也覆盖了 Antigravity。所有测试都把 `find_agy_bin` 打桩，不会找到本机的 agy。共 94 项。

## 模型来源页的卡片标签（2026-12-13）

- 登录栏下面的卡片（`p.login` 有值，即 Claude Code、Codex、Antigravity 的来源）去掉“智能体 CLI”标签和“用研究台的 … 登录”那一行：登录栏已经说明它们共用哪个登录。
- “测试”移到卡片标题行的右边（`agentTest()`，只在研究台已登录或还在用旧令牌时出现；用旧令牌时写在按钮的提示里）。标题行下面照旧显示上次测试的结果，或登录有效但这个模型用不了的原因（`agentRow()`）。
- API 来源的标签从“API”改成“API · 按调用计费”。“联网”标签不变。没有登录栏的 CLI 来源（现在没有）仍标“智能体 CLI”。
- 样式：`.prov .pv .l .grow` 撑开标题行，`.prov .pv .l .btn` 不跟着标题加粗。

## 从 GitHub 下载就能用（2026-12-13）

目标：别人下载 zip 或 clone 之后，双击 `install.bat`、`start.bat` 就能用，不需要这台电脑上的其他文件夹，也不需要手动复制令牌。

- **依赖放进仓库**：
  - `skill/`：trading-agents skill 的副本（SKILL.md、references、scripts）。路径改成相对研究台目录：`ta_common.REPO` 默认 `vendor/tradingagents-0.7.1`，`TRADINGAGENTS_REPO` 可以指向别的副本；`ta_compute.mjs` 默认用 `vendor/tradingagents-1.0.2/compute.mjs`，设了 `TA_V1` 时用那个目录的 `dist/compute`。
  - `vendor/tradingagents-0.7.1/`：TradingAgents v0.7.1（c4544913）的 `tradingagents/__init__.py`、`default_config.py` 和 `dataflows/`，逐字节相同，不含 langchain 部分。
  - `vendor/tradingagents-1.0.2/compute.mjs`：v1.0.2（647ae8b7）`dist/compute` 里九个模块用 bun 打成的一个 ESM 文件（65 KB），只依赖 `node:timers/promises`；zod 没有被用到，打包时去掉了。十个计算命令的输出和原版逐字相同（`scratchpad/compare_compute.py` 对比过）。
  - 两份都是 Apache-2.0，`LICENSE` 原样放在各自文件夹，`vendor/README.md` 写明版本、提交号和重新打包的方法。
  - `requirements.txt` 加上数据和计算脚本要的包（yfinance、pandas、stockstats 等，版本和原来 TradingAgents 环境一致）。
- **路径**（`config.py`）：`[paths]` 默认都空着。`runs_dir` 默认 `runs`，`skill_dir` 默认 `skill`，相对路径都从研究台目录算；`ta_python` 默认就是研究台自己的 Python（`sys.executable`）；`edge` 默认由 `find_browser()` 找：Edge，再 Chrome（三个 Program Files / LocalAppData 位置），再 PATH。找不到浏览器时，生成 PDF 报错说明原因。沙盒的读取范围加上 `vendor/`。
- **岗位一开始都空着**（`org.py`）：
  - `config.example.toml` 的 `[org]`、`[org.backups]` 清空。`assignment()` 没有担任者时返回 `("", [], "none")`；`position()` 的 `holder` 为空，状态 `NOT_SET`（“还没有安排模型”），`runner` 为 None；`preflight()` 把它列为 `{"role", "provider": "", "reason": NOT_SET}`；`model_jobs.ask()` 和 `pipeline` 的调用遇到空担任者直接记这个原因。
  - `update(role, "")` 调 `_clear()`：去掉保存的 holder 和 backups（effort 留着），回到 `config.toml` 的预设（如果有）。未知岗位报错。
  - `adopt_legacy_defaults()`：服务启动（以及 `run`、`resume` 命令）时调用一次。`org.json` 已有 `version: 2` 就什么都不做；有 `org.json` 或 `runs/*/run.json`（v1.0 留下的研究台）时，把 v1.0 的默认担任者写给用户没设过、`config.toml` 也没预设的岗位，没写过 backups 的岗位写上 v1.0 的备份；然后记 `version: 2`。新的研究台只记版本号，岗位保持空着。
  - 界面：组织页每个岗位的下拉框第一项是“未安排”；有空岗位时顶部有一条“把空着的岗位都设为 [模型]”；复核员没安排时，独立复核的提示换成“复核员还没有安排模型”。房间的团队面板、被卡住的提示、总助理的状态行都会写“未安排”或“还没有安排模型”。
- **一次性连接链接**（`connect.py`）：
  - `new_code()`：`secrets.token_urlsafe(24)`，只存在服务的内存里，10 分钟有效；`redeem()` 用一次就删。累计 20 次错误的码会清掉所有还没用的码（防猜）。
  - `POST /api/connect {code}`：不要令牌，换回 `{"token"}`；失效时 403，提示重新运行 start.bat 或粘贴令牌。`POST /api/connect/link`（要令牌）：给正在运行的研究台再要一个链接。
  - 页面（`app.js`）：地址里有 `#connect=<码>` 时先把它从地址栏去掉（`history.replaceState`），再换令牌、存进 `localStorage`；失败时打开令牌对话框，带上服务给的原因。对话框的说明也提到了 start.bat。
- **启动命令**（`launch.py`，`python -m desk start | open | link | deps`；`tools` 按研究台自己的查找方式报告 Node.js 和三家 CLI 在哪，给 install.ps1 用）：
  - `start`：127.0.0.1 上的端口已经是研究台（`/api/health` 答 `ok: true`）就只打开一个已连上的页面；端口被别的程序占着就报错退出；否则先检查依赖，再起服务，等 `/api/health` 通了再打开浏览器。本机请求不走系统代理。
  - `open`、`link`：用 `data/api_token.txt` 向正在运行的研究台要一个新链接，打开或打印出来。
  - `deps`：`requirements.txt` 的 sha256 和 `.venv/research-desk-requirements.sha256` 不同时运行 `pip install -r requirements.txt`，成功后写入新的值；不是虚拟环境的 Python 一律不装。`start` 每次先检查一遍，所以更新后不用手动装包。
  - `serve.py` 和 `serve` 命令照旧只起服务。
- **安装脚本**：用户决定脚本不用中文名和中文提示：`install.bat`、`start.bat`、`scripts/install.ps1` 和 `launch.py` 打印的提示都是英文、纯 ASCII（解压工具、cmd 的代码页和 Windows PowerShell 5.1 都不会弄坏它们），`.gitattributes` 固定 CRLF。`scripts/install.ps1`：找 Python 3.11 以上（py 启动器的 3.11–3.14、PATH 里的 python 但跳过 WindowsApps 的商店占位程序、LocalAppData 和 Program Files 下的 Python3*），没有就问要不要用 winget 装；建 `.venv`，用 `python -m desk deps` 装包；检查 Node.js（没有也可以用 winget 装）和三家 CLI，给出安装命令。`.venv` 已经存在但版本太旧时，请用户删掉重来，不替用户删。
- **开始使用页**（`onboarding.py`，`GET /api/setup`、`POST /api/setup/check`）：Python、Node.js、浏览器、三家 CLI 是否安装和登录、岗位安排了几个（还空着的、安排了但不可用的），`ready` 表示都齐了。检查按钮用 `ta_value.py risk SPY --days 90` 取数并在 Node 上算一次，几秒钟，不调用模型。侧栏有“开始使用”，没准备好时带一个圆点；总览顶部有提示；一个岗位都没安排的研究台打开时直接进这一页。
- **其他**：`.claude/launch.json`（写着这台电脑的路径）不再进仓库，`.gitignore` 忽略整个 `.claude/`。版本号 2.0.0。研究台按 MIT 许可发布（`LICENSE`）；`vendor/` 保留 Apache-2.0，`skill/references/` 改写自 TradingAgents 的提示词和 specs，README 的“第三方代码”一节写明了。
- **测试**：`test_backend.py` 的测试配置预设了 v1.0 的担任者（这些测试本来就按它们写）；新增 5 项：新研究台岗位空着、v1.0 研究台保留原来的安排（含 config 预设优先）、只有运行记录没有 org.json 的研究台、一次性连接、开始使用页。新增 `test_install.py` 10 项：路径默认值和相对路径、浏览器查找、没有浏览器时的报错、仓库里的 skill 和 vendor、脚本找到内置的数据层、内置计算代码能在 Node 上运行、启动命令认得出正在运行的研究台和占用端口的别的程序。

## 币种：按交易币种计算和显示（2026-12-13）

- **问题**：项目页和研究室把价值区间的单位写死成“元”，美股、港股也显示“元”。查下去，计算上也有问题：交易币种和财报币种不同的公司（港股里的内地公司、美国上市的中概股），Yahoo 的 `enterpriseValue`、`enterpriseToRevenue`、`enterpriseToEbitda`、`priceToSalesTrailing12Months` 是两种货币混算的。2026-12-13 实测：PDD 的企业价值 Yahoo 给 -3218 亿（美元市值减人民币现金），实际约 +630 亿美元；HSBC 的 EV/营收给 26.3，实际约 3.4。
- **计算**（`skill/scripts/ta_common.py`）：`info()` 返回 `one_currency(...)`。两种币种不同时，用 `fx_rate()`（Yahoo 汇率对的最新收盘，按货币对缓存在 `_FX`）把 `MIXED` 这四项按交易币种重算；拿不到汇率就去掉这四项，并在 `_currency_note` 里说明。股价、市值、每股数据、市盈率和市净率本来就是交易币种；营收、EBITDA、现金流、债务、现金，以及分析师的每股收益和营收预测，是财报币种。
- **标注**：`ta_sources.py` 给字段分别标“Trading currency”和“Reporting currency”，有 `_currency_note` 时写进来源，分析师预测旁注明目标价和预测各用什么币种；`ta_value.py comps` 注明重算过；`desk/tools/peer_metrics.py` 的同业表多一列 Currency。
- **提示词**：`roles.RULES` 第 4 条要求价位、估值和目标价都用交易币种；`roles.header()` 写明交易币种（`CURRENCY_ZH`），网络研究员的上下文里也有。
- **显示**：页面按代码判断币种（`.SS`、`.SZ`、`.BJ` 是 CNY，`.HK` 是 HKD，其余是 USD），规格卡里有 `currency` 时以它为准。中文界面写元、港元、美元，英文界面写 CNY、HKD、USD。
- **测试**：`test_currency.py` 5 项：混算的四项按交易币种重算、同一币种的不动、没有汇率时去掉、EBITDA 为负时没有 EV 倍数、来源写明每个金额的币种。没装数据包时跳过。

## 界面语言：中文和英文（2026-12-13）

第一步只做界面。报告、PDF、提示词和模型写的内容仍是中文，留给第二步。

- **页面**（`desk/ui/js/i18n.js`、`en.js`）：
  - 语言存在 `localStorage.rd_lang`（`zh` 或 `en`），第一次按 `navigator.language`；`setLang()` 存下后刷新页面。
  - `t(zh, params)` 以中文原句为键，`{name}` 是参数；英文可以是函数（处理复数）。`tv(group, value)` 把存储里的中文代码值（类型、严重程度、裁决等）显示成英文，值本身不变。
  - 每个请求都带 `X-Desk-Lang`，事件流也带（`streamEvents` 用 fetch，可以加请求头）。
  - 页面要比对服务器文字的几处，两种语言都认：完成行（`/ (完成|finished)$/`）、“已被你停止”和 “Stopped by you”、无风险利率的提醒、批准和拒绝行、投委会主席的裁决说明。
- **服务**（`desk/i18n.py`、`desk/i18n_en.py`）：
  - `LangMiddleware`（纯 ASGI，最外层）按请求头设 `LANG`（ContextVar）。
  - `app` 的 `default_response_class=i18n.DeskJSON`，渲染前按 `LANG` 翻译。注意：FastAPI 0.167 对带响应模型的路由（包括有返回类型注解的）走 `dump_json` 快路径，不经过默认响应类。`test_i18n` 检查每个路由都用 DeskJSON，且都没有 `response_field`。`report.json` 显式用普通 `JSONResponse`，不翻译。
  - `HTTPException` 的处理器翻译字符串 `detail`。事件流在建立时记下语言，每条事件翻译后再发。
  - 登录窗口：`agents.start_signin()` 按请求的语言给窗口标题，并用环境变量 `RESEARCH_DESK_LANG` 告诉 `signin.py`。
- **翻译规则**（`tr()`）：
  - 只翻译研究台自己写的句子：`i18n_en.EN` 里的原句，或带 `{参数}` 的句型。参数部分递归翻译（岗位名、阶段名、模型名、列表）。
  - 只看 `KEYS` 里的字段（text、title、detail、status、name、duty、label 等）和 `effort_names` 里的全部。类型、标签、严重程度、裁决、立场、评级、`source` 这些页面要比对或回传的值不在其中，永远不动。
  - 只有标点的句型（“a；b”“a、b”“name：why”）要求每一部分都能翻译，否则整句不动，这样模型写的句子不会只翻一半。`CLOSED` 里的参数（role、stage、ruling、verdict 等）也一样，必须是研究台自己的词。
  - 人和模型说的话不翻：`user_msg` 和 `chat` 事件、`role` 为 `user` 的消息、今天清单的事项，它们的 `text` 原样保留，哪怕正好是“继续”“研究”这样表里有的词。
  - 超过 600 字的字符串不看（那是模型正文或日志）。翻译完没有汉字时，残留的中文标点换成英文标点。
- **测试**：`test_i18n.py` 15 项：
  - 翻译：句子和句型；列表只整体翻译；模型和人写的话不动；代码值不动；默认中文；句型的参数和复数；岗位、单元、频道、阶段、思考强度、厂商名都有英文；执行端的失败原因；英文登录窗口。
  - 接口（在进程里直接调用）：错误信息按请求的语言；`/api/meta` 的中英文；每个路由都经过 DeskJSON。
  - 页面：每个 `t("…")` 都有英文；页面代码里没有漏在 `t()` 之外的中文。
