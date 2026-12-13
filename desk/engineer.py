"""The engineer post held by a model that cannot run code itself.

A Codex source with a writable sandbox (codex_engineer) writes and runs its code itself, inside the engineer sandbox.
Any other model can hold the post too (Claude, DeepSeek or another API model, a read-only Codex source): it writes
Python, the desk runs the script in the same sandbox (sandbox.command) and shows it the output, for up to ROUNDS
rounds. The model never gets a shell, and its code never runs outside the sandbox. The sandbox is Codex's, run as a
local program: the Codex CLI must be installed, but this makes no GPT call and needs no Codex login.

Outside the sandbox the desk does little, and checks what it does: it writes only the files the model names (plain
names in the task folder, never the results, never through something left at that name) and reads back only plain
files (read_plain). Before anything runs, sandbox.check proves on this machine that the sandbox holds; if it does not,
nothing runs. Code in the sandbox cannot leave a process running after its run (tested on Windows with MXC).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

from . import agents, procs, sandbox
from .config import path
from .privacy import diagnostic, redact
from .providers import ProviderError, sandbox_binary

ROUNDS = 6
RUN_TIMEOUT = 600  # seconds for one run of the script
MAX_FILE = 200_000  # characters in one file the model writes
MAX_FILES = 8  # files in one reply
SHOWN = 6000  # characters of a run's output the model sees
SHOWN_CODE = 12_000  # characters of each of its files the model sees again
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{0,39}\.(?:py|json|csv|txt|md)")
DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
RESULTS = ("result.json", "result.md")
LOG = "run_log.md"
# "### calc.py", a fence of three or more backticks, the file, the same fence; then "RUN calc.py".
BLOCK = re.compile(r"^#{2,4}[ \t]*`?([^\s`]+?)`?[ \t]*\n(`{3,})[^\n]*\n(.*?)\n\2[ \t]*$", re.M | re.S)
RUN = re.compile(r"^[ \t]*RUN[:：]?[ \t]+`?([^\s`]+?)`?[ \t]*$", re.M)


def bad_name(name: str) -> str:
    """Why the desk will not write a file of this name ('' when it will)."""
    if not NAME.fullmatch(name):
        return "文件名只能用英文字母、数字、下划线和连字符，扩展名为 .py/.json/.csv/.txt/.md，不能带目录"
    if name.split(".", 1)[0].lower() in DEVICES:
        return "这是 Windows 的保留设备名"
    if name in RESULTS:
        return "结果文件要由脚本运行时写出，不能直接给出"
    if name == LOG:
        return "这个文件名留给研究台的运行记录"
    return ""


def parse(answer: str) -> tuple[list[tuple[str, str]], str | None, list[str]]:
    """The files and the script to run in a reply, and what is wrong with it."""
    text = answer.replace("\r\n", "\n")
    files, problems = {}, []
    for name, _, content in BLOCK.findall(text):
        why = bad_name(name)
        if why:
            problems.append(f"{name}：{why}")
        elif len(content) > MAX_FILE:
            problems.append(f"{name} 太长（超过 {MAX_FILE} 个字符）")
        else:
            files[name] = content + "\n"
    if len(files) > MAX_FILES:
        problems.append(f"一次最多写 {MAX_FILES} 个文件")
    runs = RUN.findall(text)
    script = runs[-1] if runs else None
    if not script:
        problems.append("最后缺少 RUN 行：没有说要运行哪个脚本")
    elif not script.endswith(".py") or bad_name(script):
        problems.append(f"RUN 只能是当前目录里的 .py 文件：{script}")
    return list(files.items()), script, problems


def is_plain(wd: Path, name: str) -> bool:
    """A plain file directly in the task folder: not a link, not a second name for some other file."""
    target = Path(wd) / name
    try:
        st = os.lstat(target)
        inside = target.resolve().parent == Path(wd).resolve()
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and inside


def read_plain(wd: Path, name: str) -> str:
    """A file the sandboxed code left in the task folder, read only if it is a plain file there. The desk runs outside
    the sandbox, so a link left at this name must not make it read something the sandbox could not."""
    target = Path(wd) / name
    if not is_plain(wd, name):
        if not os.path.lexists(target):
            raise FileNotFoundError(name)
        raise ValueError(f"{name} 不是任务目录里的普通文件")
    before = os.lstat(target)
    with open(target, "rb") as f:
        now = os.fstat(f.fileno())  # the file actually opened is the one checked
        if now.st_nlink != 1 or (now.st_ino, now.st_dev) != (before.st_ino, before.st_dev):
            raise ValueError(f"{name} 不是任务目录里的普通文件")
        return f.read().decode("utf-8")


def write_plain(wd: Path, name: str, content: str) -> None:
    """Write a file the model named as a new plain file in the task folder. Whatever the sandboxed code left at that
    name is removed first (for a link that removes the link, never its target), then the file is created only if
    nothing is there, so the desk never writes through a link."""
    target = Path(wd) / name
    if os.path.lexists(target):
        if os.path.isdir(target):
            raise ValueError(f"{name} 是一个文件夹")
        os.unlink(target)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(content.encode("utf-8"))


def _shape(f: Path) -> str:
    try:
        if f.suffix == ".json" and f.stat().st_size < 5_000_000:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return "，JSON 对象，键：" + "、".join(map(str, list(data)[:12])) + ("…" if len(data) > 12 else "")
            if isinstance(data, list):
                first = data[0] if data else None
                keys = ("，每项的键：" + "、".join(map(str, list(first)[:10]))) if isinstance(first, dict) else ""
                return f"，JSON 数组，{len(data)} 项{keys}"
        if f.suffix in (".md", ".csv", ".txt"):
            with open(f, encoding="utf-8", errors="replace") as h:
                for line in h:
                    if line.strip():
                        return "，开头：" + line.strip()[:100]
    except (OSError, ValueError):
        pass
    return ""


def manifest(wd: Path, reads=(), limit: int = 6000) -> str:
    """The data files the script can read, with paths as the script sees them, sizes and what each starts with."""
    lines = []
    for root in map(Path, reads):
        if root.is_dir():
            for f in sorted(root.rglob("*"))[:200]:
                if f.is_file() and not f.is_symlink():
                    rel = os.path.relpath(f, wd).replace("\\", "/")
                    lines.append(f"- {rel}（{f.stat().st_size:,} 字节{_shape(f)}）")
    text = "\n".join(lines)
    if not text:
        return "（没有现成的数据文件）"
    return text if len(text) <= limit else text[:limit] + "\n…（文件太多，其余省略）"


def _tail(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else "…（前面省略）\n" + text[-n:]


def step_prompt(task: str, files: str, history: list[dict], wd: Path, rnd: int) -> str:
    text = (f"你担任研究台的执行端：只计算，不做投资判断。你不能自己运行命令：请写 Python 脚本，研究台会在执行端沙盒里"
            f"用 TradingAgents 的 Python（装有 pandas、numpy、yfinance 等）替你运行，并把输出给你看。一共最多 {ROUNDS} 轮，"
            f"这是第 {rnd} 轮。\n\n"
            "沙盒规则：脚本只能写当前目录；可以读下面列出的数据文件；联网只能访问数据源白名单里的域名（雅虎财经、SEC EDGAR、"
            "巨潮资讯、港交所披露易、FRED 等），其他地址会被拦截，所以优先用现成的数据。\n"
            "交付：脚本运行时要在当前目录写出 result.json（计算结果）和 result.md（给研究员看的说明，每个数字注明来源文件"
            "或算式），用 UTF-8 写。只运行一个脚本，用到的函数都写在这个脚本里。\n\n"
            f"任务：\n{task}\n\n可以读的数据文件（路径相对于当前目录）：\n{files}\n\n"
            "回复格式：每个文件一个标题行和一个代码块，最后一行写 RUN 和要运行的脚本名，不要写别的内容。例如：\n"
            "### calc.py\n```python\n（完整代码）\n```\nRUN calc.py\n"
            "代码里本身有 ``` 时，外层代码块改用 ````。文件名只能用英文字母、数字、下划线和连字符。")
    if not history:
        return text
    done = []
    for h in history:
        if h.get("problems"):
            done.append(f"第 {h['round']} 轮：回复有问题，没有运行：" + "；".join(h["problems"]))
        elif h.get("rc") is None:
            done.append(f"第 {h['round']} 轮：运行 {h['run']}，超时被停止")
        else:
            done.append(f"第 {h['round']} 轮：写了 {'、'.join(h['files']) or '（没有新文件）'}，运行 {h['run']}，退出码 {h['rc']}"
                        + (f"；{h['missing']}" if h.get("missing") else ""))
    last = history[-1]
    text += "\n\n已经做过的：\n" + "\n".join(done)
    if last.get("output") is not None:
        text += "\n\n上一轮运行的输出：\n" + (_tail(last["output"], SHOWN) or "（没有输出）")
    present = sorted(p.name for p in Path(wd).iterdir() if p.name != ".tmp")
    text += "\n\n当前目录里的文件：" + ("、".join(present) or "（空）")
    mine = sorted({n for h in history for n in h.get("files", []) if n.endswith(".py") and is_plain(wd, n)})
    for name in mine:
        try:
            code = read_plain(wd, name)
        except (OSError, ValueError):
            continue
        text += f"\n\n你写的 {name} 现在的内容：\n````python\n{_tail(code, SHOWN_CODE)}\n````"
    return text + "\n\n请据此修正，只需重写要改的文件，按同样的格式回复。"


def delivered(wd: Path, since: float) -> str:
    """'' when this run left both results, readable; otherwise what is missing."""
    missing = []
    for name in RESULTS:
        try:
            if os.lstat(Path(wd) / name).st_mtime < since:
                missing.append(f"{name} 不是这次运行写出的")
                continue
            text = read_plain(wd, name)
            if name.endswith(".json"):
                json.loads(text)
            elif not text.strip():
                missing.append(f"{name} 是空的")
        except FileNotFoundError:
            missing.append(f"没有写出 {name}")
        except (OSError, ValueError) as exc:  # bad JSON and bad UTF-8 are ValueErrors
            missing.append(f"{name} 不可用：{diagnostic(str(exc), 120)}")
    return "；".join(missing)


def execute(binary: str, cfg: dict, wd: Path, reads, script: str, owner: str | None) -> tuple[int | None, str]:
    """Run one script in the engineer sandbox: its exit code (None after a timeout) and its output."""
    argv = [str(path("ta_python")), "-X", "utf8", "-B", "-I", script]
    cmd = sandbox.command(binary, "engineer", cfg, wd, argv, reads)
    try:
        # Codex keeps its sandbox setup in its home folder: the desk's own, as for every desk call to Codex.
        r = procs.run(cmd, owner=owner, timeout=RUN_TIMEOUT, cwd=wd, env=agents.env("codex", procs.child_env()))
    except subprocess.TimeoutExpired:
        return None, f"运行超过 {RUN_TIMEOUT} 秒，被停止了。"
    out = r.stdout.decode("utf-8", "replace").strip()
    err = r.stderr.decode("utf-8", "replace").strip()
    return r.returncode, redact(out + ("\n[stderr]\n" + err if err else ""))


def run(provider, task: str, wd: Path, reads=(), owner: str | None = None, effort: str | None = None) -> str:
    """Have provider write the code for a compute task and run it in the engineer sandbox until the results are there."""
    binary = sandbox_binary()
    if not binary:
        raise ProviderError("执行端要用 Codex CLI 的沙盒运行代码（不调用 GPT），本机没有找到 Codex CLI，计算没有运行")
    cfg = sandbox.engineer_settings()
    ok, why = sandbox.check("engineer", cfg, binary)
    if not ok:
        raise ProviderError(f"执行端沙盒不可用，计算没有运行：{why}")
    wd = Path(wd)
    files = manifest(wd, reads)
    history: list[dict] = []
    log = [f"# 执行端运行记录\n\n写代码：{provider.label}。运行：研究台，在执行端沙盒里（{why}）。\n"]
    try:
        for rnd in range(1, ROUNDS + 1):
            procs.check(owner)
            answer = provider.complete(redact(step_prompt(task, files, history, wd, rnd)), owner=owner, effort=effort)
            procs.check(owner)
            written, script, problems = parse(answer)
            step = {"round": rnd, "files": [n for n, _ in written], "run": script, "problems": problems}
            if not problems:
                for name, content in written:
                    try:
                        write_plain(wd, name, content)
                    except (OSError, ValueError) as exc:
                        problems.append(f"{name} 写不进去：{diagnostic(str(exc), 120)}")
                if not problems and not is_plain(wd, script):
                    problems.append(f"当前目录里没有 {script}")
            if problems:
                history.append(step)
                log.append(f"## 第 {rnd} 轮\n\n回复有问题，没有运行：" + "；".join(problems) + "\n")
                continue
            since = time.time() - 0.5
            rc, output = execute(binary, cfg, wd, reads, script, owner)
            step.update(rc=rc, output=output, missing=delivered(wd, since) if rc == 0 else "")
            history.append(step)
            log.append(f"## 第 {rnd} 轮\n\n写了 {'、'.join(step['files']) or '（没有新文件）'}，运行 {script}，"
                       f"退出码 {rc if rc is not None else '超时'}" + (f"；{step['missing']}" if step["missing"] else "")
                       + "\n\n```\n" + _tail(output, 3000).replace("```", "'''") + "\n```\n")
            if rc == 0 and not step["missing"]:
                return f"已在执行端沙盒里算出结果（第 {rnd} 轮，脚本 {script}）"
        last = history[-1]
        reason = "；".join(last["problems"]) if last.get("problems") else (
            last.get("missing") or f"退出码 {last.get('rc')}：{_tail(last.get('output') or '', 200)}")
        raise ProviderError(f"{ROUNDS} 轮内没有算出结果，最后一轮：{diagnostic(reason, 300)}")
    finally:
        shutil.rmtree(wd / ".tmp", ignore_errors=True)
        try:
            write_plain(wd, LOG, "\n".join(log))
        except (OSError, ValueError):
            pass


def describe(holder) -> dict | None:
    """How the engineer post runs code with this holder, for the org page."""
    if holder is None:
        return None
    if holder.runs_code:
        return {"mode": "codex", "text": f"{holder.label} 自己写代码，并在执行端沙盒里运行。",
                "sandbox": holder.sandbox_status()}
    binary = sandbox_binary()
    got = sandbox.cached("engineer", sandbox.engineer_settings(), binary) if binary else (
        False, "本机没有找到 Codex CLI：执行端的沙盒用它运行代码，没有它计算任务不会运行")
    return {"mode": "desk", "text": f"{holder.label} 写代码，研究台在执行端沙盒里替它运行，最多 {ROUNDS} 轮修改，不调用 GPT。",
            "sandbox": None if got is None else {"ok": got[0], "detail": got[1]}}
