"""The console window the desk opens for a CLI's own login (agents.start_signin):

    python -m desk.signin "<window title>" -- <login command...>

It runs the login command in this window, so the CLI can open the browser and show its link or code, then says how
it went. The CLI stores the login in the folder the desk gave it (RESEARCH_DESK_LOGIN_DIR says which, for this
window's text); this window never sees it. The desk reads only the exit code. Standard library only: nothing of the
desk is loaded here.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time


def _title(text: str) -> None:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(text)
        except (AttributeError, OSError):
            pass


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") + 1 >= len(argv):
        print("用法：python -m desk.signin <标题> -- <登录命令>")
        return 2
    cut = argv.index("--")
    title, cmd = " ".join(argv[:cut]) or "研究台 · 登录", argv[cut + 1:]
    folder = os.environ.get("RESEARCH_DESK_LOGIN_DIR", "")
    cli = os.environ.get("RESEARCH_DESK_LOGIN_CLI") or "这个 CLI"
    _title(title)
    print(title)
    print("=" * 48)
    print("下面运行的是这个 CLI 自己的登录。它会打开浏览器（或给出一个链接）：")
    print("在浏览器里登录你的账户并授权，完成后回到研究台，状态会自动更新。")
    if folder:
        print(f"登录只保存在研究台自己的文件夹里：{folder}")
        print(f"你自己电脑上的 {cli} 不受影响。")
    print()
    sys.stdout.flush()
    try:
        code = subprocess.call(cmd)
    except OSError as exc:
        print(f"没能运行登录命令：{type(exc).__name__}: {exc}")
        code = 1
    except KeyboardInterrupt:
        code = 130
    print()
    if code == 0:
        print("登录完成。这个窗口 3 秒后自动关闭。")
        sys.stdout.flush()
        time.sleep(3)
        return 0
    print(f"登录没有完成（退出码 {code}）。看一下上面的提示，然后按回车关闭这个窗口。")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    return code or 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
