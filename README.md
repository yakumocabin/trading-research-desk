# Research Desk 投研工作台

一个由多家模型组成的研究部。每个覆盖项目对应一只股票，每次研究都是一个版本。研究走 Frame → Ground → Ideas → Plan → Build → Verify
六个阶段，产出研究报告：结论先行，含八步决策链、估值区间图、多空与风控辩论记录，每个数字都带来源或“计算/推断”标记。

它把几样东西合在一起：

- **trading-agents skill**（`skill/`）：数据脚本、估值与量化脚本（TradingAgents v1 的计算代码），以及各角色的要求。角色要求在运行时直接读取，改了 `skill/` 里的文件，这里跟着变。
- **报告的格式**：
- **组织方式**：
  - 研究部的组织、绩效、资料库；
  - 覆盖项目与沙盒；
  - 多家模型的额度；
  - 团队房间的频道、@ 提及、日常/深入讨论、讨论转任务；
  - 右栏的阶段卡、规格卡、异议台账；
  - 总助理。

## 需要什么

- Windows 10 或 11。
- Python 3.11 或更新的版本。没有的话，`install.bat` 可以用 winget 帮你装。
- Node.js：估值、风险和组合计算用它运行。同样可以用 winget 装。
- Microsoft Edge 或 Google Chrome：生成 PDF 报告用，Windows 自带 Edge。
- 至少一家模型，用你已有的订阅，不需要另外购买 API：
  - Claude 订阅（Pro 或 Max），通过 Claude Code 命令行工具；
  - ChatGPT 订阅（Plus 或 Pro），通过 Codex 命令行工具。执行端的沙盒也靠 Codex：不管执行端由谁担任，都要装 Codex（只用沙盒时不需要登录）；
  - Google 账户，通过 Antigravity（`agy`），可以不装；
  - 也可以用 DeepSeek、通义千问、Anthropic、Google AI Studio 的 API 密钥，按调用计费。

## 安装

1. 下载：在 GitHub 页面点 **Code → Download ZIP**（或者在 Releases 里下载 zip），解压到一个文件夹，例如 `D:\research-desk`。会用 git 的也可以 `git clone`。
   解压之前，可以先右键 zip 文件 → 属性 → 勾选“解除锁定”，这样双击 `.bat` 时 Windows 不会每次都提示“无法验证发布者”。
2. 双击 **`install.bat`**。它会找到 Python，在研究台目录里建一个 `.venv`，装好需要的 Python 包，然后检查 Node.js 和各家的命令行工具，缺什么就告诉你怎么装（安装和启动窗口里的提示是英文的）：

   ```powershell
   winget install OpenJS.NodeJS.LTS            # Node.js
   npm install -g @anthropic-ai/claude-code     # Claude Code（装了 Claude 桌面版的可以不装）
   npm install -g @openai/codex                 # Codex
   ```

   Antigravity 到 Google Antigravity 的官网下载安装。

## 启动

双击 **`start.bat`**。它启动研究台，并在浏览器里打开一个已经连上的页面，不用填任何令牌。那个黑色窗口就是研究台本身：关掉它，研究台就停止。

- 研究台已经在运行时，再双击 `start.bat` 只会打开一个新的、已连上的页面。
- 浏览器打开的链接里带一次性的连接码：只能用一次，10 分钟内有效。连接码换来的是研究台的访问令牌，保存在这个浏览器里；令牌本身不会出现在链接和浏览历史里。
- 想在另一个浏览器里用：在研究台目录运行 `.venv\Scripts\python.exe -m desk link`，把它打印的链接复制过去。也可以在连接对话框里粘贴访问令牌，它在 `data\api_token.txt` 里（`-m desk token` 显示这个文件的位置）。
- 服务只监听 127.0.0.1，别的电脑访问不到。API 文档在 <http://127.0.0.1:8765/docs>。
- 端口 8765 被别的程序占用时，在研究台目录新建 `config.toml`，写上 `[server]` 和 `port = 8770`（或别的数字）。
- 更新研究台后（`git pull` 或换了新的 zip），`start.bat` 发现 `requirements.txt` 变了，会先自动装好新的 Python 包。

## 第一次使用

第一次打开时，页面是左侧的 **开始使用**，按四步准备：

1. **本机程序**：Node.js 和浏览器都找到了没有。
2. **登录模型**：到“模型来源”页点“登录”。研究台登录的是它自己的一份，不影响你在这台电脑上原有的 Claude Code、Codex 和 Antigravity 登录。
3. **安排岗位**：到“组织”页，给每个岗位选一个模型。研究台一开始不替你安排任何模型，由你决定哪个岗位用哪家。可以一个个选，也可以用页面顶部的“把空着的岗位都设为 …”一次设好，再单独调整。下面“岗位与模型”一节有建议的安排。
4. **检查取数和计算**：从 Yahoo Finance 取一小段行情，用内置的计算代码算一次，确认都能用。不调用模型。

准备好后点“新研究”，输入代码（如 600036.SS、0700.HK、AAPL）开始。

## 让模型上岗

每个岗位用哪个模型由你在“组织”页选，研究台不预先安排。还没有安排模型、或者模型没接上的岗位，正式研究会停在那里等你处理，**不会悄悄换成别家模型**，因为那样会破坏复核的独立性。

研究台用自己专用的登录，和你自己电脑上的 Claude Code、Codex、Antigravity 分开：

1. 打开左侧“模型来源”页。Claude、GPT 和 Gemini 三组最上面各有一条登录栏：“Claude Code 登录”“Codex 登录”和“Antigravity 登录”。
2. 点“登录”。研究台会打开一个小窗口，运行这个 CLI 自己的登录命令。它会打开浏览器，你在浏览器里登录 Claude、ChatGPT（或 Google）账户并授权。完成后小窗口自己关掉，登录栏变成“已登录 · 套餐 · 邮箱”（Antigravity 不报告套餐，显示“Google 账户”）。
3. 在下面的卡片上点“测试”，让这个模型回复一个词，确认登录和模型都能用。这会用掉极少的额度。

登录由 CLI 自己保存在研究台的文件夹里（`data/agents/claude`、`data/agents/codex`、`data/agents/antigravity`）。研究台不读、也不另存其中的凭据，只问 CLI 有没有登录、登录的是谁。所以：

- 退出或切换研究台的登录，不影响你自己用的 Claude Code、Codex 和 Antigravity，反过来也一样；
- 你自己的设置、插件、技能、钩子、MCP 服务器和规则不会进入研究台的调用；
- 服务环境里的 `ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`GEMINI_API_KEY` 不会传给这些 CLI，研究台的调用不会悄悄改按 API 计费。

登录窗口没有出现时，展开登录栏里的“也可以在自己的 PowerShell 里登录”，复制那条命令自己运行，完成后点右上角“重新检测”。

Claude 还有一个同厂商备份：**Anthropic API**。在“模型来源”页给 `Claude Opus 5.5 · API` 填写 Anthropic API 密钥，不用重启（也可以设置环境变量 `ANTHROPIC_API_KEY` 后重启）。

**以前填过的 Claude 登录令牌**（v1.0 用 `claude setup-token` 得到的令牌，或环境变量 `CLAUDE_CODE_OAUTH_TOKEN`）：研究台登录 Claude Code 之前，它照常可用，登录栏显示“正在用旧的登录令牌”；登录之后就不再使用，可以在登录栏里删掉。研究台不再接收新的令牌。

接上之后岗位会变绿；如果没变，在“模型来源”页点“重新检测”。

接上之前也可以先试用：新建一个**沙盒**项目，在项目页把岗位换成已经接上的模型（例如填了密钥的 DeepSeek），就能在沙盒里完整跑通。

## 岗位与模型

研究台不预先安排模型。下表是建议的安排，也是 v1.0 的默认：研究和写作用一家，复核员和挑战者用另一家，复核才独立。

| 组 | 岗位 | 例 |
|---|---|---|
| 研究组 | 研究总监 | Claude Opus 5.5 |
| | 网络研究员 | Claude Sonnet 5.5 · 联网 |
| | 股票研究、量化研究、宏观策略、风险分析 | Claude Opus 5.5 |
| 多空辩论 | 多方、空方 | Claude Opus 5.5 |
| | 研究经理 | Claude Opus 5.5 |
| 投委会 | 交易员、论点检验 | Claude Opus 5.5 |
| | 激进派、保守派、中性派 | Claude Sonnet 5.5 |
| | 组合经理 | Claude Opus 5.5 |
| 复核组 | 复核员 | GPT-6.3-Astra |
| | 挑战者 | GPT-6.2-Sol |
| 执行与助理 | 执行端（写代码、跑计算，不做投资判断） | Codex · GPT-6.3-Astra |
| | 总助理 | Claude Opus 5.5 |

- **Fable 5.2**：研究总监、研究经理和组合经理原本由 Claude Fable 5.2 担任。现在的订阅用 Fable 要另外购买用量额度（usage credits），所以改由 Opus 5.5 担任。开通额度后，可以在“组织”页把它们换回 Fable，先在 Fable 卡片上点“测试”确认。
- **谁说了算**：先看项目页的覆盖设置，再看“组织”页的设置（存在 `data/org.json`），最后看 `config.toml` 的 `[org]`（默认什么都不写，岗位就空着）。
- **从 v1.0 升级**：第一次用 v2 启动时，你没在“组织”页改过的岗位，会写成 v1.0 的默认担任者和备份，原来的安排不变；以后可以在“组织”页随时改，或者选“未安排”。
- **备份**：备份只能是同一家厂商的模型。担任者不可用时，按顺序换成备份；备份也都不可用，岗位就标“不可用”，研究停下来等你处理。
- **思考强度**（effort）：在“组织”页每张岗位卡片上调，档位用担任者那家厂商自己的叫法，默认都是第三档（Claude 的 High，GPT 的“高”），存在 `data/org.json`。越高想得越深，也越慢、越耗额度。这个岗位的所有调用都按这一档：流水线、聊天、任务、格式修正，执行端写代码也是；担任者和备份各按自己有的最近一档运行，换担任者时岗位的档位不变。
  - Claude（智能体和 API）：Low / Medium / High / Extra / Max，和 Claude 应用里的叫法一样（Extra 在 API 和命令行里写作 `xhigh`）。
  - GPT：轻度 / 中 / 高 / 极高 / 最高，Codex 来源还有 Ultra（最深的推理，可能把部分工作交给子智能体，更耗额度；已实测能用）。Codex 的 Persistent（长时间持续工作）不适合研究台的单次调用，没有放进来。GPT API 来源没有 Ultra，按“最高”运行。
  - DeepSeek：low / high / max（它的 API 只有这三档；medium、xhigh 按 high 运行，DeepSeek 自己也这么换算），卡片上会写明。
  - Gemini（Antigravity 和 API）：Low / Medium / High / XHigh，和 Antigravity 模型菜单里的叫法一样；Max 和 Ultra 按 XHigh 运行。Antigravity 把档位写在模型名后面（例如 `gemini-4-hydrogen-high`），测试按 Low 运行。
  - 通义千问不能调，按模型自己的默认。
  - 研究台总是明确传档位，所以你自己在 Claude Code 或 Codex 里的设置不会带进来。
  - Claude API 在 Extra 和 Max 时把 `max_tokens` 默认提到 32000，因为思考也算在里面。回复被截断就算这次调用失败，交给备份，不会把半截回复当结果。
- **独立复核**：作者和复核员来自不同厂商，才算独立复核。报告和绩效都会标明这一点。
- **Gemini**：通过 Antigravity 的命令行工具 `agy` 接入，用研究台专用的 Google 登录（见上文），有 Gemini 4 Hydrogen 和它的联网版两张卡片。研究台调用时用自己定义的智能体：普通卡片没有任何工具，联网卡片只能搜索网页；Antigravity 自带的读写文件、运行命令、浏览器等工具都不开放。agy 会把每次调用存成一段对话（约半兆），研究台调用完就删掉自己的，留在研究台文件夹里超过一天的日志也会清掉。Gemini CLI 从 2026-06-18 起不再服务 Google AI Pro / Ultra 账户的登录，所以不再使用。另有 `Gemini 4 Hydrogen · API`：填 Google AI Studio 的 API 密钥，按调用计费。
- **其他厂商**：DeepSeek（V4.1 Flash 和 V4 Pro）和通义千问已经配好，在“模型来源”页点“填写密钥”，粘贴 API 密钥并保存即可，不用重启。Kimi、GLM 等其他 OpenAI 兼容接口，先在 `config.toml` 里加一个来源（示例见下文“配置”），再同样填写密钥。
- **额度**：侧栏显示 Codex、Claude 和 Gemini 的剩余额度，数据来自它们自己的用量记录，并标出每家厂商是否接上。Claude 的额度要等它回复过一次才有，服务重启后会清空。没到上限时，Claude 只告诉是否到了上限，不给百分比。Gemini 的额度来自研究台的 Antigravity 登录（`agy usage`），Antigravity 只报告这个账户有的额度窗口，目前只有每周一个。

## 页面

**侧栏**：额度；研究部（总览、组织、模型来源、绩效、资料库、开始使用）；正在工作的岗位；覆盖项目；最下面是总助理。“开始使用”上有个小圆点时，说明还有准备工作没完成（缺程序、没登录、岗位没安排或模型不可用）。

**收件箱（首页）**：所有需要你处理的事，例如：

- 阶段完成等你批准；
- 岗位不可用；
- 运行失败；
- 任务等待批准；
- 复核有阻断异议；
- 价格触发了入场或止损价。

收件箱下面是覆盖项目卡片。

**项目页**：

- 最新结论和触发价；
- 历次评级与股价的走势图；
- 运行列表；
- 本项目的岗位覆盖。

**团队房间**（每次研究一个）：

- **频道**：全员、研究、多空、投委、复核。阶段输出会自动归到对应频道。
- **讨论**：在输入框用 `@` 点名岗位。
  - **日常**模式：被点名的岗位各自简短回答。
  - **深入讨论**：先由牵头人回答，再请其他人补充，最后牵头人收束。
  - **讨论转任务**：把频道里新的讨论整理成待批准的任务。
- **右栏**：
  - 六个阶段的进度；
  - 规格卡（暂停时可以改同业、无风险利率、期限、问题）；
  - 异议台账（阻断/建议）；
  - 团队成员与担任模型。
- **标签页**：
  - 任务看板；
  - 结论台账（可以对任何结论提异议）；
  - 报告（预览、PDF、在新窗口打开）；
  - 来源。

**组织**：

- 每个岗位的担任者、备份和思考强度，可以直接改；担任者选“未安排”就把模型拿掉；
- 还有空着的岗位时，顶部可以把它们一次都设成同一个模型；
- 页面顶部会提醒复核是否还独立。

**开始使用**：本机程序、模型登录、岗位安排的状态，以及一次取数和计算的检查（见上文“第一次使用”）。

**模型来源**（侧栏“组织”下面一项）：

- 按厂商分组的全部模型来源，标明是否可用，可以“重新检测”；
- Claude、GPT 和 Gemini 三组最上面是研究台专用的 Claude Code、Codex 和 Antigravity 登录：登录、切换账号、退出登录，并显示登录的套餐（Antigravity 不报告）和邮箱。退出前会确认，有工作正在用它时会提醒；
- 登录栏下面的卡片不另外标注怎么登录，登录栏已经说明；“测试”在卡片标题的右边。API 来源的卡片标“API · 按调用计费”，能联网的标“联网”；
- 每张卡片都有“测试”：让这个模型回复一个词，确认登录（或密钥）和模型都能用，用掉极少的额度。测试证明登录无效时，同一个 CLI 的卡片一起标成“未通过测试”；只是某个模型不在套餐里（例如要另买用量额度）时，只标那一张；
- API 密钥在这里填写、测试、更换、删除；
- Codex 卡片还显示它的沙盒检查结果。

**绩效**：

- 三个团队目标：
  - 引用的数字能在来源里找到，算式能复算；
  - 复核独立、阻断异议在定稿前解决；
  - 满 20 个交易日的评级方向命中率。
- 每个岗位：完成数、一次通过复核的比例、返工、提前发现的问题、你的反馈。
- 评级回测：相对基准的超额收益。

沙盒项目和克隆出来的样例不计入“全部覆盖”。

**资料库**：搜索所有报告和来源的全文。

**总助理**：侧栏底部打开。它照看所有覆盖项目：告诉你哪里在等你、哪里出了问题，可以帮你打开项目、开始新研究、批准阶段。它还管一份“今天”清单，没做完的事项会顺延到第二天。

## 界面语言

侧栏底部的“中 / EN”切换界面语言。选择存在这个浏览器里，第一次打开时跟随浏览器的语言。

- 选英文后，界面上的按钮、说明、状态都是英文。研究台自己写的话也是英文：事件、提示、收件箱、错误、岗位和职责，以及点“登录”时打开的登录窗口。
- 研究内容暂时还是中文，不翻译：报告和 PDF，模型写的结论、讨论、异议和回复，以及你自己输入的文字。
- 评级显示两种语言，例如“Hold 持有”；价值区间的单位按币种显示（见下文“币种”）。

## 币种

价值区间、触发价、目标价和估值都按股票的**交易币种**计算和显示：A 股是人民币（元），港股是港元，美股是美元；英文界面写作 CNY、HKD、USD。

交易币种和财报币种不同的公司（港股里的内地公司、美国上市的中概股），Yahoo 有几项是两种货币混算的。例如拼多多以美元交易、用人民币出财报，Yahoo 的企业价值是美元市值减去人民币现金，结果是负数。研究台取数时，用最新汇率把企业价值、EV/营收、EV/EBITDA、市销率这四项按交易币种重算；拿不到汇率就去掉这四项，不用 Yahoo 的错数。

- 股价、市值、每股数据、市盈率和市净率本来就是交易币种。
- 营收、EBITDA、现金流、债务、现金这些财报数字，以及分析师的每股收益和营收预测，仍是财报币种。来源里分别标明“交易币种”和“财报币种”。
- 同业指标表多了一列“币种”。
- 各岗位的提示里写明交易币种，要求价位和估值都用这个币种。

## 六个阶段

| 阶段 | 谁 | 做什么 | 产出 |
|---|---|---|---|
| Frame 立题 | 研究总监 | 读公司概况，定同业、估值方法、要回答的问题、要上网查的事实 | 规格卡 |
| Ground 取证 | 网络研究员 + 数据脚本 | 查无风险利率、分红、政策等；跑数据包、三表、市场、风险、指标、同业 | 来源 S1…Sn |
| Ideas 专家 | 股票研究、量化、宏观、风险 | 股票研究先定估值设定，工具算估值（DCF、情景、反向 DCF、可比；银行保险用剩余收益模型），四位专家并行写报告 | 专家报告、结论 |
| Plan 决策 | 多方、空方、研究经理、交易员 | 多空辩论 N 轮 → 研究经理裁决评级 → 交易员给价位和止损 | 评级、交易方案 |
| Build 成稿 | 激进/保守/中性、论点检验、组合经理 | 风控辩论 → 预期差与事前验尸 → 最终决策 → 报告初稿 | 初稿 PDF |
| Verify 核验 | 机器 + 复核员 + 挑战者 | 机器核对引用的数字和算式；另一家模型独立复核和反方挑战；作者回应；复核员裁决；需要时组合经理修订 | 定稿 PDF、核验记录 |

新研究有两种模式：

- **逐阶段确认（gated）**：每个阶段结束后暂停，等你在收件箱或房间里批准。暂停的研究不占研究线程，别的研究可以先跑；服务重启后仍停在原处；停止后再“继续”，也会先回到没批准的那道闸门。
- **自动（auto）**：一口气跑完。

## 任务、决策、异议

每个项目有一本台账，编号在项目内递增：任务 `T-001`、决策 `D-001`、异议 `F-001`。

- **任务**：阶段里的每个角色输出都是一个任务。你也可以在房间里加任务，或把讨论转成任务。任务分两种：
  - **分析**：由岗位写依据和结论。
  - **计算**：由执行端在 `runs/<id>/work/T-xxx/` 里写代码、跑出 `result.json` 和 `result.md`，结果登记为一条“计算”来源。

  每个任务完成后，都由复核员独立复核：先跑机器核对，再由复核员给出意见。复核失败或被停止时，任务上显示“复核失败”或“复核已停止”，可以点“重新复核”，分析本身不重做。讨论任务的结论要经过复核，才会通过“修订报告”进入决策。

  **执行端的沙盒**（`desk/sandbox.py`）：只有你批准的计算任务，执行端才能写文件、联网，而且是在 Codex 的权限配置里运行，Windows 上用 Codex 的 MXC 沙盒。沙盒管的是代码，不是模型，所以执行端可以由任何模型担任：

  - Codex（配置了 `sandbox = "workspace-write"` 的来源）自己写代码，并在沙盒里运行。
  - 其他模型（Claude、DeepSeek、只读的 GPT 来源等）只写代码，由研究台替它在同一个沙盒里运行（`desk/engineer.py`）。模型拿不到命令行；运行的输出交回给它修改，最多 6 轮，直到脚本写出 `result.json` 和 `result.md`。研究台只替它写进任务目录里的普通文件名，读回结果时只读普通文件，不跟随链接。这个沙盒同样要本机装着 Codex CLI，但只用它的沙盒程序，不调用 GPT，不占 GPT 额度，也不需要登录 Codex。每轮写了什么、运行结果如何，都记在任务目录的 `run_log.md` 里。
  - 沙盒的设置在 `[engineer]` 里（`network`、`allowed_domains`、`read_paths`），两种方式共用；“组织”页的执行端卡片会写明由谁运行代码，以及最近一次沙盒检查的结果。

  无论哪种方式，沙盒里的代码：

  - 读：系统工具、TradingAgents 的 Python、技能目录、这项研究的 `ground/` 和自己的任务目录；读不到研究台的 `data/`（访问令牌、模型密钥、研究台专用的 Claude Code 和 Codex 登录）、`~/.codex`、`~/.claude`、`~/.ssh`，也看不到 Windows 凭据管理器里的条目。
  - 写：只有自己的任务目录（临时文件也放在里面，结束后删掉）。
  - 联网：只经过 Codex 的代理，只能访问数据源白名单里的域名（雅虎财经、SEC EDGAR、巨潮、港交所披露易、FRED、Polymarket、StockTwits，见 `sandbox.DATA_DOMAINS`，可用 `allowed_domains` 改）；绕过代理的直连会被拦截。
  - 不能在任务目录里建指向别处的链接，运行结束后也留不下还在运行的进程（都已实测）。
  - 第一次运行计算任务前，研究台会在沙盒里跑一段检查脚本，确认读不到 `data/`、写不了任务目录以外的地方、建不了指向数据目录的链接、直连被拦截。检查不通过就不运行计算，不会退回到不受限的模式。“组织”页的执行端卡片和“模型来源”里的 Codex 卡片显示最近一次检查结果，点“重新检测”会再查一遍。
  - 还开着的口子：DNS 查询（只能带出沙盒读得到的东西，也就是这项研究自己的材料），以及本机 127.0.0.1 上的服务。研究台自己的 API 要访问令牌，而沙盒读不到令牌。

  聊天、流水线和复核里，Codex 一律只读、本机命令不联网，也在同样的权限配置里运行，读不到 `data/`；哪怕某个岗位交给了执行端的来源也一样。开了网页搜索的来源（`search = true`）照常能搜：搜索由 OpenAI 那边执行，不经过本机（已实测）。研究台调用 Codex 时都不加载你自己的 `~/.codex/config.toml` 和已保存的命令规则：那里的插件、MCP 服务器和 `sandbox_mode` 是给你自己用 Codex 时的，MCP 工具和预先批准的命令都在沙盒之外运行。GPT 的思考强度按岗位设置（见下文“思考强度”）。
- **异议**：
  - 分两级：**阻断**（致命的，或针对决定性结论的重要异议）和**建议**（其余的）。
  - 复核员、挑战者和你都可以对任何结论提异议。
  - 作者回应（接受并修订，或用证据反驳），复核员裁决（成立或驳回）。作者没回应的异议也会交给复核员裁决；复核员漏裁的，会先被要求补裁一次。
  - **有阻断异议没有裁决，报告只出初稿**：封面标“初稿（N 条阻断异议未裁决）”，核验记录里列出是哪几条，收件箱里有一条提醒。你可以在“结论”里逐条裁决（成立或驳回，可写理由，写进报告的核验记录），全部裁决后点“定稿”（只重新生成报告，不调用模型）；也可以点“重新复核”，让作者回应、复核员再裁决一次。首次 Verify、重新复核和修订报告都走这道检查。
  - 对已完成的研究提异议，会立即让作者回应、复核员裁决并重建报告；首次核验（Verify）还没跑完的，异议留给 Verify 处理，不会跳过复核直接定稿。
- **决策**：组合经理的最终决策、裁决和修订都记成决策。研究完成后，可以点“修订报告”，让组合经理根据新的任务结果和异议重写决策、出新版报告。

**模型输出的结构校验**（`desk/outputs.py`）：每个岗位的 JSON 都按研究台要读的字段检查。缺正文、评级不在五档里这类问题，会让同一个模型修正一次，还不行就换备选来源。价位不是数字、裁决漏了异议这类问题，也修正一次，之后照收并记下。标签写错、数字写成文字这类小问题直接就地修正，不再调用模型。每次修正都记在事件里，也存进该岗位输出的 `_meta.format_fixes`。

## 报告

和 600036 那份 PDF 同一格式：

1. 封面：评级、6 个指标、4 条核心结论、估值区间图、交易卡片。
2. 导读：八步决策链、目录、图例。
3. 第 1–4 章：决策链。
4. 第 5–9 章：证据。
5. 第 10–11 章：辩论。
6. 附录 A：来源、方法、数据缺口、免责声明。
7. 附录 B：核验记录。

数字右上角的标记：

- `S3`：来源编号。附录 A 列出全部来源，可以点击跳转。
- `计算`：可复算的计算结果。
- `推断`：分析判断。

## 停止与继续

- 房间右上角的“停止”只停这个研究正在做的事：
  - 研究在跑：整条流水线停下，状态变成“已停止”；
  - 研究已完成：只停进行中的对话和任务，研究本身仍是“完成”。
- 顶栏的“全部停止”停下所有研究、对话、任务和总助理。
- “继续”从断点接着跑，已完成的角色不会重跑。
- 服务重启时，进行中的研究会标为“中断”，可以继续。

## 给你的程序用

```python
import sys; sys.path.insert(0, r"D:\research-desk\clients")   # 换成你的研究台目录
from research_desk_client import Desk

desk = Desk()                                  # 读取 data\api_token.txt
run = desk.create("600036.SS", question="现在值得增持吗？")
for ev in desk.stream(run["id"]):
    print(ev["who"], ev["text"])
state = desk.get(run["id"])
print(state["result"])                         # rating, fair_value, plan, objections, independent_review
desk.download_pdf(run["id"], "600036.pdf")

desk.chat(run["id"], "股权成本提高到 11% 会怎样？", to=["equity"])
t = desk.create_task(run["id"], "用 11% 股权成本重算估值", owner="equity", kind="compute", approve=True)
```

所有接口都要 `Authorization: Bearer <token>`。加请求头 `X-Desk-Lang: en`，状态、事件和错误信息就是英文；不加是中文。报告（`report.json` 等）和模型写的内容不翻译。完整列表和示例见 `docs/v2-backend-notes.md` 与 <http://127.0.0.1:8765/docs>。主要接口：

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/runs` | 新研究：`symbol`、`project`、`mode`（auto/gated）、`question`、`position`、`horizon`、`rf`、`peers`、辩论轮数 |
| GET | `/api/runs` · `/api/runs/{id}` | 列表 · 状态（规格卡、阶段、团队、结果、台账摘要） |
| GET | `/api/runs/{id}/stream` | 实时事件（SSE） |
| GET | `/api/runs/{id}/claims` · `/sources` · `/tasks` · `/decisions` · `/findings` | 结论 · 来源 · 任务 · 决策 · 异议 |
| POST | `/api/runs/{id}/advance` | 暂停时批准继续，可带 `spec_patch`（与新建研究同样的取值限制）和 `stage`（只批准这道闸门，研究已经走到别处时返回 409） |
| POST | `/api/runs/{id}/objections` | 对结论提异议 |
| POST | `/api/runs/{id}/objections/{oid}/ruling` | 你来裁决一条没有裁决的异议：`ruling` 取“成立”或“驳回”，`note` 写理由（可选） |
| POST | `/api/runs/{id}/finalize` | 阻断异议都裁决后，把等待裁决的初稿定稿（不调用模型；还有未裁决的返回 409） |
| POST | `/api/runs/{id}/chat` · `/chat/to-tasks` | 在频道里讨论 · 讨论转任务 |
| POST | `/api/runs/{id}/tasks` · `/tasks/{tid}/approve` · `/reject` · `/review` | 新任务 · 批准 · 驳回 · 复核失败后重新复核 |
| POST | `/api/runs/{id}/revise` · `/reverify` | 修订报告 · 重新核验（首次核验完成后才可用） |
| POST | `/api/runs/{id}/stop` · `/resume` · `/api/stop-all` | 停止 · 继续 · 全部停止 |
| GET | `/api/runs/{id}/report.pdf` · `.html` · `.json` | 报告 |
| GET/POST/PATCH | `/api/projects` · `/api/projects/{pid}` · `/clone` | 覆盖项目 · 岗位覆盖 · 克隆到沙盒 |
| GET/PUT | `/api/org` · `/api/org/{position}` | 组织与岗位担任者 |
| PUT | `/api/org/{position}/effort` | 岗位的思考强度：`{"effort": "low"}`，可选 low、medium、high、xhigh、max、ultra（只有 Codex 有，别的来源按 max） |
| PUT/DELETE | `/api/providers/{id}/key` | 保存（请求体 `{"key": "..."}`）或删除某个 API 来源的密钥；响应只含是否已设置和结尾 4 位 |
| POST | `/api/providers/{id}/test` | API 来源：用厂商的模型列表测试密钥，不生成内容；CLI 来源：让模型回复一个词 |
| POST · GET | `/api/providers/{id}/login` | 在这台电脑上打开 Claude Code 或 Codex 自己的登录窗口 · 查看登录窗口和登录状态 |
| POST | `/api/providers/{id}/logout` | 退出研究台的 Claude Code、Codex 或 Antigravity 登录（你自己的不受影响）；没有专用登录时删除旧的 Claude 令牌 |
| GET | `/api/inbox` · `/api/performance` · `/api/repository` · `/api/quota` | 收件箱 · 绩效 · 资料库 · 额度 |
| GET/POST/DELETE | `/api/commander` · `/api/today` | 总助理 · 今天清单 |

## 配置

`config.example.toml` 是完整的默认配置（模型来源、岗位、备份、路径），不要改它。要改什么，就写进 `config.toml`（自己新建，放在研究台目录），它会覆盖同名的项，例如：

```toml
[org]
reviewer = "deepseek"            # 预设复核员为 DeepSeek（先在“模型来源”页填密钥）；组织页的选择优先

[providers.kimi]                 # 加一个 OpenAI 兼容来源
kind = "openai_compat"
vendor = "kimi"
label = "Kimi"
model = "kimi-k2"
base_url = "https://api.moonshot.cn/v1"
api_key_env = "MOONSHOT_API_KEY"
```

**Claude Code 和 Codex 的登录**：研究台专用，由 CLI 自己保存在 `data/agents/claude`（作为 `CLAUDE_CONFIG_DIR`）和 `data/agents/codex`（作为 `CODEX_HOME`）。研究台从不读取其中的凭据文件，只运行 CLI 自己的 `auth status`、`login status` 和 Codex app-server 的 `account/read`，看有没有登录、登录的是谁；登录和退出也都交给 CLI 自己的命令。Codex 能用 Windows 凭据管理器时存在那里，否则存成它文件夹里的文件（`[agents] codex_credentials`，默认 `auto`）。研究台的 Codex 沙盒设置也放在 `data/agents/codex`，不再用 `~/.codex`。

**Antigravity 的登录**：agy 没有指定登录位置的设置，它把登录放在家目录的 `~/.gemini` 下，和你自己的 Antigravity 应用、命令行、IDE 共用。所以研究台运行 agy 时把它的家目录（`USERPROFILE` 和 `HOME`）指向 `data/agents/antigravity`，登录、它自己的设置和对话都留在那里。研究台只运行 `agy login --status`、`agy models` 和 `agy usage --json`，从不读取登录文件。这个文件夹里还有研究台写的两个智能体定义（`.gemini/config/agents/research-desk.md` 和 `research-desk-web.md`）和一份设置（`.research-desk/settings.json`）：拒绝读写文件、运行命令、读网页、调用 MCP 等所有工具动作，并用最严格的审核模式，没有终端的调用遇到要审核的动作一律按拒绝处理。

三个文件夹都在 `data/` 下，沙盒里的代码读不到。

**旧的 Claude 登录令牌**和 API 密钥存在同一个地方、按同样的方式保护，存为 `CLAUDE_CODE_OAUTH_TOKEN`。研究台还没有自己的 Claude Code 登录时，它只交给 `claude` 子进程；登录之后不再使用。

在“模型来源”页填写的密钥按环境变量名保存在 `data/model_keys.json`。在 Windows 下用你的 Windows 账户加密（DPAPI），换一个 Windows 用户就解不开；在其他系统上只做了编码，靠文件权限保护。用同一个环境变量的来源共用一把密钥，例如 DeepSeek 的两个模型都用 `DEEPSEEK_API_KEY`。界面里填的密钥优先；没有填，就读同名环境变量。密钥不会通过 API 返回（界面只显示结尾 4 位），不会写进日志、事件和报告，也不会放进子进程的环境变量。Codex（执行端和复核）在沙盒里读不到 `data/`，所以它运行的代码既拿不到密钥文件，也拿不到访问令牌。服务自己环境里的模型密钥和令牌也不会传给子进程：数据脚本、报告渲染和 Edge 一个都拿不到，Claude Code、Codex 和 Antigravity 也拿不到（它们只用研究台自己的登录）。名字像凭据的其他环境变量（带 TOKEN、SECRET、PASSWORD、API_KEY 等字样）也一律不传给子进程；执行端沙盒里的代码只看得到系统的基本变量。“测试”只请求厂商的模型列表，不生成内容，用来确认密钥有效、配置的模型名还在。测试证明密钥无效（HTTP 401/403）时，共用这把密钥的来源都会标成“未通过测试”；模型名已下线时，只标那一个来源。被标出的来源按不可用处理，岗位改用备选或停下来，直到换了密钥或重新测试通过。这个结果只记在内存里，服务重启后要重新测试；网络不通不算失败。发给模型的提示词和记下的输出都会先脱敏。

## 以后开放给别人

现在服务只监听 127.0.0.1，并检查 Host 头，浏览器里的其他网页无法调用它。要开放给别人，至少需要：

- 放到带 TLS 的反向代理后面；
- 在 `allowed_hosts` 里加上域名；
- 按用户发令牌（现在只有一个）；
- 加限流和用量配额；
- 想清楚消耗的是谁的模型额度：现在用的是研究台登录的 Claude、ChatGPT 和 Google 账户（通常就是你本人的）。

## 文件

```
LICENSE              MIT 许可
install.bat          安装：Python 虚拟环境（.venv）和 Python 包，检查 Node.js 和各家 CLI（scripts/install.ps1）
start.bat            启动研究台并打开已连上的浏览器页面
config.example.toml  默认配置；config.toml 只写你要覆盖的项
skill/               trading-agents skill 的副本：角色要求（references/）、数据和计算脚本（scripts/）
vendor/              TradingAgents 的代码（Apache-2.0）：v0.7.1 的数据层、v1.0.2 的计算代码，见 vendor/README.md
data/
  api_token.txt      API 令牌（不要外传）
  model_keys.json    界面里填的 API 密钥（Windows 下加密）
  agents/            研究台专用的 Claude Code 登录（claude/）、Codex 登录与沙盒设置（codex/）、Antigravity 的家目录（antigravity/），由 CLI 自己保存
  org.json           组织页安排的岗位担任者、备份和思考强度
  projects/          覆盖项目（台账编号、岗位覆盖、默认值）
  commander.json     总助理对话；today.json 今天清单；prices.json 收盘价缓存；feedback.jsonl 你的反馈
runs/<id>/           每次研究：
                       run.json 状态 · events.jsonl 事件 · ledger.json 任务与决策
                       sources.json 来源 · claims.json 结论与异议
                       ground/ 取证数据 · roles/ 角色输出 · calls/ 每次模型调用的提示词与回答
                       work/ 执行端的计算目录 · report/ 报告
desk/                pipeline.py 六个阶段 · room.py 房间讨论与任务 · org.py 岗位 · providers.py 模型来源
                     agents.py 研究台专用的 CLI 登录 · signin.py 登录小窗口
                     ledger.py 台账 · evidence.py 机器核对 · render.py 报告重建 · commander.py 总助理
                     inbox.py · performance.py · repository.py · server.py API · ui/ 页面
                     i18n.py 英文界面时翻译研究台自己写的话 · i18n_en.py 这些话的英文（页面的英文在 ui/js/en.js）
desk/tools/          ri_model.py 剩余收益模型 · peer_metrics.py · price_series.py
clients/             Python 客户端
docs/                v2-design.md 设计 · v2-backend-notes.md 接口与实现说明
```

命令行（在研究台目录下用 `.venv\Scripts\python.exe -m desk …`）：

| 命令 | 作用 |
|---|---|
| `start` | 启动服务并打开已连上的浏览器页面（`start.bat` 就是这条）；已经在运行时只打开页面 |
| `open` · `link` | 给正在运行的研究台打开一个已连上的页面 · 打印一个一次性连接链接，给别的浏览器用 |
| `serve` | 只启动服务 |
| `deps` | 把 `requirements.txt` 装进 `.venv` |
| `token` | 显示令牌文件的位置 |
| `providers` | 查看哪些模型可用 |
| `run 600036.SS [--project P]` | 不开服务直接跑一次研究 |
| `resume <id>` | 继续一次中断的研究 |
| `report <id> [--draft]` | 重建报告 |
| `migrate` | 把旧运行归入覆盖项目、补建台账 |
| `clone <id> --project P` | 把一次研究复制到另一个项目 |

## 许可

研究台按 MIT 许可发布，见 [LICENSE](LICENSE)。`vendor/` 里的第三方代码保留它自己的许可，见下文。

## 第三方代码

`vendor/` 里是 [TradingAgents](https://github.com/TauricResearch/TradingAgents)（TauricResearch）的部分代码，按 Apache License 2.0 随研究台分发，许可证原文在各自的文件夹里：

- v0.7.1 的数据层（`tradingagents/dataflows`），原样复制；
- v1.0.2 的计算代码（估值、风险、指标、组合优化等），打包成一个文件 `compute.mjs`，计算结果和原版一致。

版本、提交号和重新打包的方法见 `vendor/README.md`。`skill/references/` 里的角色和方法说明，改写自 TradingAgents v0.7.1 的提示词和 v1.0.2 的 `specs`（同样是 Apache License 2.0），每个文件开头注明了出处。

本系统的输出仅供研究参考，不构成投资建议。
