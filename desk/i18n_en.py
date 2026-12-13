"""English for the words the desk itself writes: statuses, messages, errors, event lines, labels (i18n.py).

Keys are the Chinese the code writes, verbatim. A key with {name} parts is a template: each part matches any text,
which is then translated in turn (a role name, a stage, a model's label...). The English may be a function of the
parts when a count needs a plural. Position names come from roles.py and org.py, so they are not repeated here.
Reports, model prompts and whatever a model writes are not translated."""
from __future__ import annotations

import re

_PART = re.compile(r"\{(\w+)\}")


def _fill(text: str, parts: dict) -> str:
    return _PART.sub(lambda m: parts.get(m.group(1), m.group(0)), text)


def _count(parts: dict, key: str) -> int:
    try:
        return int(str(parts.get(key, "")).replace(",", "").strip())
    except ValueError:
        return 2


def plural(one: str, many: str, key: str = "n"):
    """English with a count in it: `one` when the count is 1."""
    return lambda parts: _fill(one if _count(parts, key) == 1 else many, parts)


# Words only ever translated inside a sentence (a template's part), never as a whole value: some of them are also
# values the interface compares, such as a ruling.
PARAMS = {
    "成立": "upheld",
    "驳回": "dismissed",
    "有异议": "objections",
    "通过": "passed",
    "备注": "notes",
    "裁决异议": "rule on objections",
    "定稿": "finalize",
    "无回应": "no response",
    "A 股": "China A-shares",
    "港股": "Hong Kong",
    "美股": "US",
}

# Pieces replaced wherever they appear, inside any translated value.
FRAGMENTS = {"[已隐藏]": "[hidden]"}

EN = {
    # ---- separators: a list of things the desk joined, each translated (only when every item is) ----
    "{a}；{b}": "{a}; {b}",
    "{a}、{b}": "{a}, {b}",
    "{name}：{why}": "{name}: {why}",

    # ---- providers.py: statuses, tests, calls ----
    "可用": "Available",
    "可用（旧令牌）": "Available (old token)",
    "在「模型来源」页点「登录」，用你的 Claude 账户登录研究台（要装有 Claude 桌面版或 Claude Code）。":
        "Click Sign in on the Model sources page and sign the desk in with your Claude account (needs the Claude "
        "desktop app or Claude Code).",
    "在「模型来源」页点「登录」，用你的 ChatGPT 账户登录研究台（要装有 Codex CLI）。":
        "Click Sign in on the Model sources page and sign the desk in with your ChatGPT account (needs Codex CLI).",
    "在「模型来源」页点「登录」，用你的 Google 账户登录研究台（要装有 Antigravity CLI，agy）。":
        "Click Sign in on the Model sources page and sign the desk in with your Google account (needs Antigravity "
        "CLI, agy).",
    "在「模型来源」页填写 API 密钥，或设置环境变量 {env}。":
        "Enter an API key on the Model sources page, or set the environment variable {env}.",
    "研究台登录的 Google 账户在 Antigravity 里用不了 {model}（能用的：{listed}）。":
        "The Google account the desk signed in with cannot use {model} in Antigravity (it can use: {listed}).",
    "{detail}；网页搜索由 OpenAI 那边执行，不受沙盒影响":
        "{detail}; web search runs on OpenAI's side and is not affected by the sandbox",
    "{label} 调用失败（{err}）": "{label} call failed ({err})",
    "研究台还没有登录 {cli}：在「模型来源」页点「登录」。":
        "The desk is not signed in to {cli} yet: click Sign in on the Model sources page.",
    "登录有效，{label} 可以使用。": "The sign-in works; {label} can be used.",
    "旧令牌有效，{label} 可以使用。": "The old token works; {label} can be used.",
    "{label} 测试没有通过：{said}": "{label} failed the test: {said}",
    "登录有效，但额度暂时用完了：{said}": "The sign-in works, but the quota is used up for now: {said}",
    "旧令牌有效，但额度暂时用完了：{said}": "The old token works, but the quota is used up for now: {said}",
    "登录无效或已过期：{said}": "The sign-in is invalid or has expired: {said}",
    "旧令牌无效或已过期：{said}": "The old token is invalid or has expired: {said}",
    "登录有效，但 {label} 要用另外购买的用量额度（usage credits）。可以在 claude.ai 的用量设置里开通，或把它担任的岗位换成别的 Claude 模型。":
        "The sign-in works, but {label} needs separately bought usage credits. Turn them on in the usage settings "
        "on claude.ai, or give its positions to another Claude model.",
    "旧令牌有效，但 {label} 要用另外购买的用量额度（usage credits）。可以在 claude.ai 的用量设置里开通，或把它担任的岗位换成别的 Claude 模型。":
        "The old token works, but {label} needs separately bought usage credits. Turn them on in the usage "
        "settings on claude.ai, or give its positions to another Claude model.",
    "{label} 测试失败（{err}）。": "{label} test failed ({err}).",
    "这个来源用登录，没有 API 密钥可填。": "This source uses a sign-in; there is no API key to enter.",
    "还没有填写密钥。": "No key entered yet.",
    "密钥无效或没有权限（HTTP {code}）。": "The key is invalid or lacks permission (HTTP {code}).",
    "密钥无效或没有权限（HTTP {code}）。{detail}": "The key is invalid or lacks permission (HTTP {code}). {detail}",
    "{label} 返回 HTTP {code}：{detail}": "{label} returned HTTP {code}: {detail}",
    "密钥有效，{model} 可以使用。": "The key works; {model} can be used.",
    "密钥有效，但模型 {model} 不在可用列表里（可用：{models}）。":
        "The key works, but the model {model} is not in the list of available models (available: {models}).",
    "连不上 {host}（{err}）。": "Cannot reach {host} ({err}).",
    "{label} 返回了无效的模型列表。": "{label} returned an invalid model list.",
    "{label} 请求失败（HTTP {code}）：{detail}": "{label} request failed (HTTP {code}): {detail}",
    "{label} 的回复超过 max_tokens 上限，被截断了。可以调低这个岗位的思考强度，或在 config.toml 里给这个来源调高 max_tokens。":
        "{label}'s reply hit the max_tokens limit and was cut off. Lower this position's effort, or raise "
        "max_tokens for this source in config.toml.",
    "{label} 没有返回正文": "{label} returned no text",
    "{label} 沙盒配置无效：{err}": "{label} has an invalid sandbox setting: {err}",
    "执行端沙盒不可用，计算没有运行：{why}": "The engineer sandbox is unavailable, so the calculation did not run: {why}",
    "{label} 退出（{code}）：{said}": "{label} exited ({code}): {said}",
    "{who} 未返回正文": "{who} returned no text",
    "{who} 未返回正文：{err}": "{who} returned no text: {err}",
    # model labels from config.toml
    "{model} · 联网": "{model} · web",
    "通义千问 {model}": "Qwen {model}",
    # effort levels (providers.EFFORT_NAMES)
    "轻度": "Light",
    "中": "Medium",
    "高": "High",
    "极高": "Extra high",
    "最高": "Max",
    # vendors (providers.VENDORS)
    "通义千问": "Qwen",
    "智谱": "Zhipu",
    "其他": "Other",

    # ---- agents.py: the desk's own CLI sign-ins ----
    "Claude 订阅": "Claude subscription",
    "API 计费": "API billing",
    "ChatGPT 账户": "ChatGPT account",
    "API 密钥": "API key",
    "Google 账户": "Google account",
    "没能查询 Claude 登录状态（{err}）": "Could not check the Claude sign-in ({err})",
    "Claude 返回了无法识别的登录状态": "Claude returned a sign-in status the desk does not recognize",
    "没能查询 Codex 登录状态（{why}；{err}）": "Could not check the Codex sign-in ({why}; {err})",
    "没能查询 Antigravity 登录状态（{err}）": "Could not check the Antigravity sign-in ({err})",
    "请在终端运行：{cmd}": "Run this in a terminal: {cmd}",
    "{cli} 的登录窗口已经打开。在那个窗口和浏览器里完成登录，或者关掉它再点「登录」。":
        "The {cli} sign-in window is already open. Finish signing in there and in the browser, or close it and click "
        "Sign in again.",
    "登录窗口已打开：在那个窗口和浏览器里完成登录，这里会自动更新。":
        "The sign-in window is open: finish signing in there and in the browser, and this page updates by itself.",
    "登录窗口已关闭。": "The sign-in window closed.",
    "登录没有完成（原因在那个窗口里）。可以再点一次「登录」。":
        "Sign-in did not finish (the window says why). You can click Sign in again.",
    "研究台没能退出 {cli} 登录：{detail}": "The desk could not sign out of {cli}: {detail}",
    "研究台没能退出 {cli} 登录。": "The desk could not sign out of {cli}.",
    "研究台已退出 {cli} 登录。你自己电脑上的 {cli2} 不受影响。":
        "The desk signed out of {cli}. The {cli2} on your computer is not affected.",

    # ---- org.py: positions, units, channels, stages ----
    "还没有安排模型：到「组织」页给这个岗位选一个。": "No model yet: pick one for this position on the Organization page.",
    "未配置此来源": "This source is not configured",
    "未安排": "Not assigned",
    "未知岗位": "Unknown position",
    "未知岗位或来源": "Unknown position or source",
    "备选必须为同厂商的已配置来源": "Backups must be configured sources from the same vendor",
    "思考强度只能是 {levels}": "Effort must be one of {levels}",
    "研究组": "Research team",
    "多空辩论": "Bull/bear debate",
    "投委会": "Investment committee",
    "复核组": "Review team",
    "执行与助理": "Engineer & assistant",
    "全员": "Everyone",
    "研究": "Research",
    "多空": "Bull/bear",
    "投委": "Committee",
    "复核": "Review",
    "问题、标的、同业和方法": "Question, stock, peers and method",
    "行情、财报、公告和外部事实": "Prices, financials, filings and outside facts",
    "估值设定，四位专家分析": "Valuation setup; four specialists analyze",
    "多空辩论、研究经理裁决、交易方案": "Bull/bear debate, research manager's ruling, trading plan",
    "风控辩论、论点检验、组合经理决策": "Risk debate, thesis review, portfolio manager's decision",
    "机器核对、独立复核、异议裁决、定稿": "Machine checks, independent review, rulings on objections, final report",
    # duties (roles.py ROLES, org.py _EXTRA)
    "立题：确认标的、同业、方法和要查的外部事实；不判断好坏":
        "Frames the research: confirms the stock, peers, method and the outside facts to check; judges nothing",
    "只检索并转述带链接和日期的外部事实，不分析": "Only finds and reports outside facts with links and dates; no analysis",
    "业务、业绩、估值：只描述和测量，不下结论": "Business, results, valuation: describes and measures; draws no conclusion",
    "趋势、动量、价位、收益风险、情绪：只描述和测量":
        "Trend, momentum, price levels, return and risk, sentiment: describes and measures",
    "与这家公司相关的宏观、利率、汇率、政策背景": "The macro, rates, FX and policy background that matters to this company",
    "价格、资产负债表和事件风险，各配一个早期信号": "Price, balance-sheet and event risks, each with an early warning sign",
    "只提出看多论据并反驳空方": "Only makes the bull case and rebuts the bears",
    "只提出看空论据并反驳多方": "Only makes the bear case and rebuts the bulls",
    "裁决多空辩论，给出评级和策略": "Rules on the bull/bear debate; gives a rating and a strategy",
    "把研究计划变成价位、仓位和止损": "Turns the research plan into price levels, position sizes and stops",
    "为更大仓位和更宽止损辩护": "Argues for larger positions and wider stops",
    "为更小仓位和更严条件辩护": "Argues for smaller positions and stricter conditions",
    "权衡两方，提出折中方案": "Weighs both sides and proposes a middle course",
    "预期差与事前验尸：用反方检验论点": "Expectation gap and pre-mortem: tests the thesis against the other side",
    "最终评级、执行摘要、评级变化条件": "Final rating, executive summary, conditions for changing the rating",
    "独立复核数字、来源和逻辑": "Independently checks the numbers, sources and logic",
    "独立提出最强的反方意见": "Independently raises the strongest counter-arguments",
    "写代码、跑计算、取数据，不做投资判断": "Writes code, runs calculations and fetches data; makes no investment calls",
    "照看所有覆盖项目和你的一天": "Looks after all your coverage and your day",

    # ---- engineer.py: who runs the engineer's code, and its results ----
    "{label} 自己写代码，并在执行端沙盒里运行。": "{label} writes the code and runs it in the engineer sandbox itself.",
    "{label} 写代码，研究台在执行端沙盒里替它运行，最多 {n} 轮修改，不调用 GPT。":
        "{label} writes the code and the desk runs it in the engineer sandbox, with up to {n} rounds of fixes and "
        "no GPT call.",
    "本机没有找到 Codex CLI：执行端的沙盒用它运行代码，没有它计算任务不会运行":
        "Codex CLI was not found on this computer: the engineer sandbox runs code with it, so calculation tasks "
        "cannot run without it",
    "执行端要用 Codex CLI 的沙盒运行代码（不调用 GPT），本机没有找到 Codex CLI，计算没有运行":
        "The engineer runs code in the Codex CLI sandbox (no GPT call); Codex CLI was not found on this computer, "
        "so the calculation did not run",
    "已在执行端沙盒里算出结果（第 {rnd} 轮，脚本 {script}）":
        "Result computed in the engineer sandbox (round {rnd}, script {script})",
    "{n} 轮内没有算出结果，最后一轮：{reason}": "No result within {n} rounds; last round: {reason}",
    "退出码 {rc}：{out}": "Exit code {rc}: {out}",
    "运行超过 {n} 秒，被停止了。": "Ran over {n} seconds and was stopped.",
    "执行端 · {label}": "Engineer · {label}",
    "执行端未交付可用的计算结果：{why}": "The engineer delivered no usable result: {why}",
    "执行端未交付脚本和计算结果": "The engineer delivered no script or result",
    "退出码 {rc}：": "Exit code {rc}",
    # what was wrong with the engineer's last round (part of the task's error)
    "文件名只能用英文字母、数字、下划线和连字符，扩展名为 .py/.json/.csv/.txt/.md，不能带目录":
        "File names may use only English letters, digits, underscores and hyphens, end in .py/.json/.csv/.txt/.md "
        "and have no folder",
    "这是 Windows 的保留设备名": "This is a reserved Windows device name",
    "结果文件要由脚本运行时写出，不能直接给出": "Result files must be written by the script when it runs, not given directly",
    "这个文件名留给研究台的运行记录": "This file name is kept for the desk's run log",
    "{file} 太长（超过 {n} 个字符）": "{file} is too long (over {n} characters)",
    "一次最多写 {n} 个文件": "At most {n} files at a time",
    "最后缺少 RUN 行：没有说要运行哪个脚本": "The RUN line is missing at the end: no script was named to run",
    "RUN 只能是当前目录里的 .py 文件：{script}": "RUN can only name a .py file in the current folder: {script}",
    "{file} 不是任务目录里的普通文件": "{file} is not a plain file in the task folder",
    "{file} 是一个文件夹": "{file} is a folder",
    "{file} 不是这次运行写出的": "{file} was not written by this run",
    "{file} 是空的": "{file} is empty",
    "没有写出 {file}": "{file} was not written",
    "{file} 不可用：{why}": "{file} is unusable: {why}",

    # ---- sandbox.py ----
    "Codex 沙盒没有启动（{err}）": "The Codex sandbox did not start ({err})",
    "Codex 沙盒没有运行检查脚本：{said}": "The Codex sandbox did not run the check script: {said}",
    "能读到研究台的数据目录": "can read the desk's data folder",
    "能写任务目录以外的位置": "can write outside the task folder",
    "不能写任务目录": "cannot write the task folder",
    "能在任务目录里建指向数据目录的链接": "can link to the data folder from the task folder",
    "能绕过代理直连外网": "can reach the internet directly, bypassing the proxy",
    "联网代理没有启用": "the network proxy is not on",
    "沙盒检查未通过：{problems}": "Sandbox check failed: {problems}",
    "只读沙盒：读不到数据目录和登录文件，本机命令不联网":
        "Read-only sandbox: no access to the data folder or sign-in files, and local commands have no network",
    "沙盒检查通过：读不到数据目录和登录文件，只能写任务目录，联网只走代理（{n} 个数据域名），直连被拦截":
        "Sandbox check passed: no access to the data folder or sign-in files, writes only to the task folder, "
        "network only through the proxy ({n} data domains), direct connections blocked",
    "沙盒检查通过：读不到数据目录和登录文件，只能写任务目录，本机命令不联网":
        "Sandbox check passed: no access to the data folder or sign-in files, writes only to the task folder, and "
        "local commands have no network",
    "allowed_domains 里有无效域名：{names}": "allowed_domains has invalid domains: {names}",
    "沙盒路径含有命令行特殊字符：{path}": "The sandbox path contains command-line special characters: {path}",

    # ---- onboarding.py ----
    "npm install -g @anthropic-ai/claude-code（装了 Claude 桌面版就不用再装，它自带 Claude Code）":
        "npm install -g @anthropic-ai/claude-code (not needed with the Claude desktop app, which includes Claude Code)",
    "到 Google Antigravity 的官网下载安装，装好后的命令是 agy":
        "download it from the Google Antigravity website; once installed, the command is agy",
    "用你的 Claude 订阅（Pro 或 Max）。": "Uses your Claude subscription (Pro or Max).",
    "用你的 ChatGPT 订阅（Plus 或 Pro）。执行端的沙盒也靠它：不管执行端由谁担任，都要装 Codex。":
        "Uses your ChatGPT subscription (Plus or Pro). The engineer sandbox relies on it too: install Codex whoever "
        "holds the engineer position.",
    "用你的 Google 账户和 Google AI 订阅，可以不装。": "Uses your Google account and Google AI subscription; optional.",
    "取到了 Yahoo Finance 的行情，估值和风险计算也正常。":
        "Fetched prices from Yahoo Finance, and the valuation and risk calculations work.",
    "取数或计算没有成功（没有找到 Node.js）：{said}": "Fetching data or calculating failed (Node.js not found): {said}",
    "取数或计算没有成功：{said}": "Fetching data or calculating failed: {said}",

    # ---- keystore.py ----
    "已保存的密钥无法解密（可能换了 Windows 用户），请重新填写。":
        "The saved key cannot be decrypted (the Windows user may have changed); enter it again.",
    "这是研究台的访问令牌（rd_ 开头），不是模型的 API 密钥。":
        "This is the desk's access token (it starts with rd_), not a model API key.",
    "密钥里有空格、换行或中文字符，请重新复制一次。": "The key contains spaces, line breaks or Chinese characters; copy it again.",
    "密钥长度不对，请确认复制完整。": "The key has the wrong length; make sure you copied all of it.",
    "无法读取已保存的密钥文件。": "Cannot read the saved key file.",
    "密钥环境变量名无效。": "Invalid key environment variable name.",

    # ---- server.py ----
    "项目不存在": "Coverage not found",
    "这个连接链接已经失效：它只能用一次，10 分钟内有效。再运行一次 start.bat 会打开新的链接，也可以粘贴访问令牌。":
        "This connect link is no longer valid: it works once, within 10 minutes. Run start.bat again to open a new "
        "link, or paste the access token.",
    "股票代码不能为空": "The ticker cannot be empty",
    "现在等待批准的是 {stage}，不是 {other}": "The stage waiting for approval is {stage}, not {other}",
    "修改规格卡：{fields}": "Edited the spec card: {fields}",
    "批准 {stage}，继续研究": "Approved {stage}; research continues",
    "用户修改了规格卡：{fields}": "You edited the spec card: {fields}",
    "用户对 {claim} 提出异议：{text}": "You objected to {claim}: {text}",
    "Verify 阶段会处理这条异议（运行停下时调用 /resume 继续）":
        "The Verify stage will handle this objection (if the run has stopped, call /resume to continue)",
    "运行或报告修订正在进行": "A run or a report revision is in progress",
    "首次复核还没有完成：请用「继续」(/resume) 跑完 Verify":
        "The first review is not finished: use Continue (/resume) to finish Verify",
    "已停止进行中的对话和任务": "Stopped the chats and tasks in progress",
    "当前状态无法继续：{status}": "Cannot continue from this status: {status}",
    "继续运行（已完成的角色不会重跑）": "Continuing (finished roles are not rerun)",
    "没有这个模型来源": "No such model source",
    "这个来源用研究台专用登录，没有 API 密钥可填：在「模型来源」页点「登录」。":
        "This source uses the desk's own sign-in, so there is no API key to enter: click Sign in on the Model "
        "sources page.",
    "这个来源用本机登录，没有 API 密钥可填。": "This source uses a sign-in on this computer; there is no API key to enter.",
    "请提供字符串类型的密钥。": "Provide the key as a string.",
    "这个来源没有研究台专用的登录。": "This source has no sign-in of the desk's own.",
    "没能打开登录窗口（{err}）。可以复制卡片上的命令，在自己的 PowerShell 里运行。":
        "Could not open the sign-in window ({err}). You can copy the command on the card and run it in your own "
        "PowerShell.",
    "已删除旧的登录令牌。": "Deleted the old sign-in token.",
    "旧令牌来自环境变量 {env}，研究台删不掉：请自己去掉这个变量。":
        "The old token comes from the environment variable {env}, which the desk cannot delete: remove the variable "
        "yourself.",
    "研究台本来就没有登录。": "The desk was not signed in.",
    "请指定一条消息或一个任务": "Name a message or a task",
    "任务不存在": "Task not found",
    "消息不存在": "Message not found",
    "天数须在 1 至 36500 之间": "Days must be between 1 and 36500",
    "服务重启，运行中断；调用 resume 可以从断点继续":
        "The service restarted and the run was interrupted; call resume to continue from where it stopped",

    # ---- store.py: runs and stages ----
    "Frame 立题": "Frame",
    "Ground 取证": "Ground",
    "Ideas 专家": "Ideas",
    "Plan 决策": "Plan",
    "Build 成稿": "Build",
    "Verify 核验": "Verify",
    "新研究：{symbol}（逐阶段确认）": "New research: {symbol} (stage by stage)",
    "新研究：{symbol}（自动）": "New research: {symbol} (automatic)",
    "{stage}：开始": "{stage}: started",
    "{stage}：完成": "{stage}: done",
    "{stage}：等待确认": "{stage}: waiting for approval",
    "{stage}：失败": "{stage}: failed",
    "{stage}：跳过": "{stage}: skipped",
    "用户": "You",
    "你": "You",

    # ---- pipeline.py: the research run ----
    "岗位不可用": "A position is unavailable",
    "已被你停止": "Stopped by you",
    "有岗位没有可用的模型：在组织页安排或更换后继续":
        "Some positions have no usable model: assign or change them on the Organization page, then continue",
    "{role} 开始工作（{label}）": "{role} started work ({label})",
    "{role} 的输出不符合格式（{why}），要求修正": "{role}'s output did not match the format ({why}); asked for a fix",
    "{name}：两次输出都不可用（{err}）": "{name}: neither output was usable ({err})",
    "{role} 的输出有 {n} 处格式问题已处理：{fixes}":
        plural("{role}'s output had {n} format issue, handled: {fixes}",
               "{role}'s output had {n} format issues, handled: {fixes}"),
    "{role} 完成": "{role} finished",
    "模型输出不符合格式：{why}": "The model output did not match the format: {why}",
    "{stage} 阶段完成，等待确认后继续（可以先修改规格卡或提出异议）":
        "{stage} stage done; waiting for your approval to continue (you can edit the spec card or raise objections "
        "first)",
    "研究完成，报告停在初稿：还有阻断异议没有裁决": "Research done; the report is held at draft: blocking objections have no ruling",
    "研究完成，报告已定稿": "Research done; the report is final",
    "运行失败：{err}": "Run failed: {err}",
    "规格卡已生成": "Spec card ready",
    "网络报道（{who} 检索）": "Web report (found by {who})",
    "无风险利率取 {v}%[{sid}]": "Risk-free rate {v}%[{sid}]",
    "网络检索不可用：{err}": "Web search unavailable: {err}",
    "取证完成：{n} 份来源": plural("Evidence gathered: {n} source", "Evidence gathered: {n} sources"),
    "估值设定缺少必须由分析师给出的假设：{items}，退回补齐":
        "The valuation setup lacks assumptions the analyst must give: {items}; sent back to fill them in",
    "估值设定仍缺少：{items}": "The valuation setup still lacks: {items}",
    "ri.cases（至少熊/基准/牛）": "ri.cases (at least bear/base/bull)",
    "scenarios（至少熊/基准/牛）": "scenarios (at least bear/base/bull)",
    "情景概率之和应为 1": "Scenario probabilities must add up to 1",
    "报告初稿已生成": "Draft report ready",
    "已确定评级": "Rating set",
    "机器核对：数字 {a}/{b} 在来源中找到，算式 {c}/{d} 复算一致；正文数字标注率 {cov}":
        "Machine checks: {a}/{b} numbers found in the sources, {c}/{d} calculations recompute the same; {cov} of "
        "the numbers in the text carry a mark",
    "报告已定稿": "Report final",
    "没有需要回应的异议": "No objections to answer",
    "（作者没有回应这条异议）": "(The author did not answer this objection)",
    "已完成裁决": "Rulings done",
    "复核员没有裁决这些阻断异议，报告会停在初稿，请在结论页裁决：{ids}":
        "The reviewer did not rule on these blocking objections, so the report stays at draft; rule on them under "
        "Claims: {ids}",
    "裁决要求修订最终决策，组合经理重写": "The rulings call for a revised final decision; the portfolio manager is rewriting it",
    "按裁决修订": "Revise per the rulings",
    "（原指向不存在的结论 {cid}）{text}": "(Originally aimed at a claim that does not exist: {cid}) {text}",
    "{role} 提出 {n} 条异议": plural("{role} raised {n} objection", "{role} raised {n} objections"),
    "作者与复核员或挑战者使用了同一家厂商的模型，复核独立性受限。":
        "The authors and the reviewer or challenger use models from the same vendor, so the review is not fully "
        "independent.",
    "报告停在初稿：{n} 条阻断异议没有裁决（{names}）。在结论页逐条裁决后点「定稿」，或点「重新复核」让复核员裁决":
        plural("The report is held at draft: {n} blocking objection has no ruling ({names}). Rule on it under "
               "Claims and click Finalize, or click Review again to have the reviewer rule",
               "The report is held at draft: {n} blocking objections have no ruling ({names}). Rule on each under "
               "Claims and click Finalize, or click Review again to have the reviewer rule"),
    "按新异议复核后，报告已重新生成并定稿": "Reviewed with the new objections; the report was rebuilt and finalized",
    "复核失败：{err}": "Review failed: {err}",
    # an older desk wrote this warning; runs from then still carry it
    "复核不是独立的：作者与复核员用的是同一类模型（Claude 未登录时作者回落到 Astra）。登录 Claude 后重跑可获得 Claude 写作、Astra 复核的独立核验。":
        "The review is not independent: the authors and the reviewer used the same kind of model (the authors fell "
        "back to Astra while Claude was not signed in). Sign in to Claude and rerun for an independent check, with "
        "Claude writing and Astra reviewing.",

    # ---- ground.py and pipeline.py: data steps, sources ----
    "运行：{step}": "Running: {step}",
    "{step} 失败：{err}": "{step} failed: {err}",
    "公司概况（ta_data.py profile）": "Company profile (ta_data.py profile)",
    "数据包 ta_data.py bundle（行情、指标、基本面、新闻、情绪）":
        "Data bundle ta_data.py bundle (prices, indicators, fundamentals, news, sentiment)",
    "年度三表": "Annual financial statements",
    "跨市场概览": "Cross-market overview",
    "定期报告清单": "Periodic filings",
    "收益与风险": "Returns and risk",
    "技术指标": "Technical indicators",
    "价格序列（图表用）": "Price series (for charts)",
    "DCF 输入与 WACC": "DCF inputs and WACC",
    "同业指标": "Peer metrics",
    "同业指标（按估值设定）": "Peer metrics (per the valuation setup)",
    "可比公司估值": "Comparable company valuation",
    "剩余收益模型": "Residual income model",
    "反向 DCF": "Reverse DCF",
    "情景估值": "Scenario valuation",
    "公司概况、估值倍数与分析师目标价": "Company profile, valuation multiples and analyst targets",
    "Yahoo Finance，ta_data.py profile": "Yahoo Finance, ta_data.py profile",
    "行情、技术指标与核验快照": "Prices, technical indicators and verification snapshot",
    "Yahoo Finance 日线（前复权）+ stockstats 指标，ta_data.py bundle":
        "Yahoo Finance daily prices (forward-adjusted) + stockstats indicators, ta_data.py bundle",
    "基本面、三表、公司概况与一致预期": "Fundamentals, financial statements, company profile and consensus estimates",
    "Yahoo Finance，ta_data.py bundle": "Yahoo Finance, ta_data.py bundle",
    "公司与宏观新闻": "Company and macro news",
    "Yahoo Finance 新闻，ta_data.py bundle": "Yahoo Finance news, ta_data.py bundle",
    "社交情绪（StockTwits / Reddit / 新闻标题）": "Social sentiment (StockTwits / Reddit / news headlines)",
    "数据包没有生成文件（exit {code}）：{said}": "The data bundle produced no file (exit {code}): {said}",
    "{title}：没有取到（{why}）": "{title}: not fetched ({why})",
    "利润表": "Income statement",
    "资产负债表": "Balance sheet",
    "现金流量表": "Cash flow statement",
    "{statement}（年度，近 4 期）": "{statement} (annual, last 4 periods)",
    "Yahoo Finance，ta_data.py statement": "Yahoo Finance, ta_data.py statement",
    "跨市场概览：指数、利率、汇率、商品": "Cross-market overview: indices, rates, FX, commodities",
    "Yahoo Finance，ta_data.py markets": "Yahoo Finance, ta_data.py markets",
    "CNINFO 巨潮资讯，ta_data.py filings": "CNINFO, ta_data.py filings",
    "收益与风险（对 {bench}）": "Returns and risk (vs {bench})",
    "沪深 300 ETF": "CSI 300 ETF",
    "恒生指数": "Hang Seng Index",
    "标普 500 ETF": "S&P 500 ETF",
    "TradingAgents v1 计算代码，ta_value.py risk": "TradingAgents v1 compute code, ta_value.py risk",
    "技术指标（RSI、MACD、均线、布林、ATR、ADX、KDJ）":
        "Technical indicators (RSI, MACD, moving averages, Bollinger, ATR, ADX, KDJ)",
    "TradingAgents v1 计算代码，ta_value.py indicators": "TradingAgents v1 compute code, ta_value.py indicators",
    "价格序列没有取到：{why}": "Price series not fetched: {why}",
    "{market} 没有无风险利率，DCF 输入跳过（在规格卡填 rf，或让网络检索补上）":
        "{market} has no risk-free rate; DCF inputs skipped (fill in rf on the spec card, or let web search find it)",
    "Yahoo Finance + TradingAgents v1 wacc，ta_value.py inputs": "Yahoo Finance + TradingAgents v1 wacc, ta_value.py inputs",
    "同业指标没有取到：{why}": "Peer metrics not fetched: {why}",
    "同业指标（{n} 家）": plural("Peer metrics ({n} company)", "Peer metrics ({n} companies)"),
    "Yahoo Finance，peer_metrics.py": "Yahoo Finance, peer_metrics.py",
    "Yahoo Finance，ta_value.py comps": "Yahoo Finance, ta_value.py comps",
    "DCF 估值与敏感性": "DCF valuation and sensitivity",
    "TradingAgents v1 dcf，ta_value.py dcf": "TradingAgents v1 dcf, ta_value.py dcf",
    "反向 DCF：现价隐含的增长": "Reverse DCF: growth implied by the price",
    "TradingAgents v1 dcf，ta_value.py reverse": "TradingAgents v1 dcf, ta_value.py reverse",
    "情景估值（熊 / 基准 / 牛）": "Scenario valuation (bear / base / bull)",
    "TradingAgents v1 scenarios，ta_value.py scenarios": "TradingAgents v1 scenarios, ta_value.py scenarios",
    "剩余收益模型缺少 {missing}，没有运行": "The residual income model lacks {missing} and did not run",
    "剩余收益模型失败：{said}": "The residual income model failed: {said}",
    "剩余收益模型：情景、敏感性与同业回归": "Residual income model: scenarios, sensitivity and peer regression",
    "ri_model.py（由 600036 报告的银行估值脚本通用化）":
        "ri_model.py (generalized from the bank valuation script of the 600036 report)",

    # ---- evidence.py: machine checks ----
    "{item} 在 {sid} 中找到": "{item} found in {sid}",
    "{item} 未在 {sid} 中找到": "{item} not found in {sid}",
    "{item} 来源 {sid} 不存在": "{item}: source {sid} does not exist",
    "{calc} = {got}，与所写结果 {result} 不符": "{calc} = {got}, which does not match the stated result {result}",
    "算式无法复算：{calc}（{err}）": "Cannot recompute: {calc} ({err})",
    "标为数据，但没有引用来源": "Tagged as data but cites no source",

    # ---- room.py: chat, tasks, rulings, revisions ----
    "{role}正在回答": "{role} is replying",
    "新任务等待批准：{title}": "New task waiting for approval: {title}",
    "{lead}把讨论整理成 {n} 个任务，等你批准":
        plural("{lead} turned the discussion into {n} task for your approval",
               "{lead} turned the discussion into {n} tasks for your approval"),
    "开始处理：{title}": "Started: {title}",
    "任务分析完成：{title}": "Task analysis done: {title}",
    "审阅 {task}": "Review {task}",
    "已交给复核员审阅": "Sent to the reviewer",
    "有异议": "Objections",
    "通过": "Passed",
    "有异议：{n} 条异议已入台账": "Objections: {n} logged in the ledger",
    "有异议：{n} 条异议已入台账，另有 {m} 条一般意见":
        "Objections: {n} logged in the ledger, plus {m} general comments",
    "有异议，另有 {m} 条一般意见": "Objections, plus {m} general comments",
    "通过，另有 {m} 条一般意见": "Passed, plus {m} general comments",
    "复核完成：{verdict}": "Review done: {verdict}",
    "已批准：{title}": "Approved: {title}",
    "已拒绝：{title}": "Rejected: {title}",
    "{fid} 裁决{ruling}": "{fid} ruled {ruling}",
    "{fid} 裁决{ruling}：{note}": "{fid} ruled {ruling}: {note}",
    "裁决 {fid}（针对 {claim}）：{ruling}": "Ruled on {fid} (on {claim}): {ruling}",
    "投委会主席：{note}": "Chair: {note}",
    "投委会主席裁决": "Ruled by the chair",
    "阻断异议都已裁决，报告已定稿": "Every blocking objection has a ruling; the report is final",
    "定稿失败：{err}": "Finalizing failed: {err}",
    "报告已修订；{held}": "Report revised; {held}",
    "报告已修订并定稿": "Report revised and finalized",
    "修订完成": "Revision done",
    "服务重启，任务中断": "The service restarted and the task was interrupted",
    "服务重启，回复中断": "The service restarted and the reply was interrupted",
    "未知频道": "Unknown channel",
    "请指定最多四个有效岗位": "Name up to four valid positions",
    "任务格式不正确": "The task is malformed",
    "任务需要标题、有效岗位和类型": "A task needs a title, a valid position and a type",
    "回复缺少正文": "The reply has no text",
    "本频道没有可整理的新讨论": "This channel has no new discussion to turn into tasks",
    "没有生成有效任务": "No valid tasks came out",
    "分析缺少正文": "The analysis has no text",
    "只有复核失败或被停止的已完成任务可以重新复核": "Only finished tasks whose review failed or was stopped can be reviewed again",
    "仅待批准任务可处理": "Only tasks waiting for approval can be decided",
    "研究完成后才能{what}": "You can {what} only after the research is done",
    "报告正在修订或定稿，完成后再试": "The report is being revised or finalized; try again when it is done",
    "裁决只能是「成立」或「驳回」": "A ruling must be upheld or dismissed",
    "异议不存在": "Objection not found",
    "这条异议已经裁决过": "This objection already has a ruling",
    "报告不在等待裁决的初稿状态": "The report is not a draft waiting for rulings",
    "还有 {n} 条阻断异议没有裁决：{ids}":
        plural("{n} blocking objection has no ruling yet: {ids}", "{n} blocking objections have no ruling yet: {ids}"),
    "研究完成后才能修订报告": "You can revise the report only after the research is done",
    "组合经理不可用：{reason}": "The portfolio manager is unavailable: {reason}",

    # ---- inbox.py ----
    "批准继续": "Approve and continue",
    "{stage} 完成，等你批准": "{stage} done: waiting for your approval",
    "可以先在规格卡里改同业、无风险利率或问题。": "You can change the peers, the risk-free rate or the question on the spec card first.",
    "打开组织": "Open Organization",
    "继续": "Continue",
    "运行失败": "Run failed",
    "运行中断": "Run interrupted",
    "从断点继续": "Resume from where it stopped",
    "报告停在初稿：{n} 条阻断异议待裁决":
        plural("The report is held at draft: {n} blocking objection awaits a ruling",
               "The report is held at draft: {n} blocking objections await a ruling"),
    "{ids}。逐条裁决后点「定稿」，或重新复核。": "{ids}. Rule on each and click Finalize, or review again.",
    "去裁决": "Rule",
    "重新复核": "Review again",
    "{n} 个任务等待批准": plural("{n} task waiting for approval", "{n} tasks waiting for approval"),
    "去批准": "Approve",
    "任务复核有阻断异议": "A task review has blocking objections",
    "打开任务": "Open the task",
    "{label}已触发": "{label} hit",
    "收盘价 {last}，触发价 {price}": "Close {last}, trigger {price}",
    "新一轮研究": "New research round",
    "止损": "Stop",
    "入场": "Entry",

    # ---- performance.py ----
    "样本不足": "Too few samples",
    "每个数字可追溯": "Every number traceable",
    "引用的数字在来源中找到": "Cited numbers found in the sources",
    "算式复算一致": "Calculations recompute the same",
    "正文数字带标记": "Numbers in the text carry a mark",
    "复核独立且有效": "Independent, effective review",
    "作者与复核员来自不同厂商": "Authors and reviewer from different vendors",
    "阻断异议在定稿前解决": "Blocking objections settled before the final report",
    "评级经得起检验": "Ratings that hold up",
    "满 20 个交易日的评级方向命中": "Rating direction right after 20 trading days",

    # ---- projects.py, today.py, commander.py, jobs.py ----
    "项目编号无效": "Invalid coverage id",
    "请填写项目名称、类型和股票代码": "Enter the coverage name, type and ticker",
    "名称和状态不能为空": "Name and status cannot be empty",
    "请先停止运行再克隆": "Stop the run before cloning",
    "请填写事项": "Enter an item",
    "事项不存在": "Item not found",
    "请输入问题": "Enter a question",
    "总助理回复缺少正文": "The commander's reply has no text",
    "此项工作正在进行": "This work is already in progress",

    # ---- render.py, model_jobs.py ----
    "生成报告失败：{err}": "Building the report failed: {err}",
    "报告 PDF 正被其他程序打开，新版本另存为 {file}": "The report PDF is open in another program; the new version was saved as {file}",
    "{source} 未配置": "{source} is not configured",
    "两次输出都不可用：{err}": "Neither output was usable: {err}",
    "回复缺少 JSON 对象": "The reply has no JSON object",
    "无法完成工作：{why}": "Could not do the work: {why}",

    # ---- outputs.py: format fixes reported in the run's events ----
    "{where} 缺失，按「{default}」处理": "{where} missing; treated as \"{default}\"",
    "{where} 缺失": "{where} missing",
    "{where} 为空或不是文本，已去掉": "{where} empty or not text; removed",
    "{where} 应为非空文本": "{where} must be non-empty text",
    "{where}「{v}」不在 {choices} 中，按「{default}」处理": "{where} \"{v}\" is not one of {choices}; treated as \"{default}\"",
    "{where}「{v}」不在 {choices} 中，已去掉": "{where} \"{v}\" is not one of {choices}; removed",
    "{where} 应为 {choices} 之一，收到「{v}」": "{where} must be one of {choices}; got \"{v}\"",
    "{where}「{v}」按「{got}」处理": "{where} \"{v}\" treated as \"{got}\"",
    "{where}「{v}」不是数字，已去掉": "{where} \"{v}\" is not a number; removed",
    "{where} 应为数字，收到「{v}」": "{where} must be a number; got \"{v}\"",
    "{where}「{v}」已转为数字": "{where} \"{v}\" converted to a number",
    "{where} 不是列表，已去掉": "{where} is not a list; removed",
    "{where} 应为列表": "{where} must be a list",
    "{where}[{i}] 无效，已舍弃": "{where}[{i}] invalid; dropped",
    "{where}[{i}] 无效，已舍弃（{why}）": "{where}[{i}] invalid; dropped ({why})",
    "{where} 不是对象，已去掉": "{where} is not an object; removed",
    "{where} 应为对象": "{where} must be an object",
    "漏掉了这些异议：{ids}": "These objections were left out: {ids}",
    "这些异议编号不在本次清单里：{ids}": "These objection ids are not in this list: {ids}",
    "输出不是合法的 JSON 对象": "The output is not a valid JSON object",
    "输出不是 JSON 对象": "The output is not a JSON object",
    "{items} 等 {n} 处": "{items}, {n} in all",
}


def table() -> dict:
    """EN with the positions' names (roles.py, org.py), Chinese to English."""
    from .org import _EXTRA
    from .roles import ROLES
    names = {zh: en for zh, en, *_ in (*ROLES.values(), *_EXTRA.values())}
    return {**names, **EN}
