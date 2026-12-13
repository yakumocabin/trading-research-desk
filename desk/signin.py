"""The console window the desk opens for a CLI's own login (agents.start_signin):

    python -m desk.signin "<window title>" -- <login command...>

It runs the login command in this window, so the CLI can open the browser and show its link or code, then says how
it went. The CLI stores the login in the folder the desk gave it (RESEARCH_DESK_LOGIN_DIR says which, for this
window's text); this window never sees it. The desk reads only the exit code. RESEARCH_DESK_LANG ("en" or "zh") is
the language of the page that opened it. Standard library only: nothing of the desk is loaded here.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

TEXT = {
    "zh": dict(
        usage="用法：python -m desk.signin <标题> -- <登录命令>",
        title="研究台 · 登录",
        cli="这个 CLI",
        intro="下面运行的是这个 CLI 自己的登录。它会打开浏览器（或给出一个链接）：\n"
              "在浏览器里登录你的账户并授权，完成后回到研究台，状态会自动更新。",
        folder="登录只保存在研究台自己的文件夹里：{folder}",
        mine="你自己电脑上的 {cli} 不受影响。",
        failed="没能运行登录命令：{err}",
        done="登录完成。这个窗口 3 秒后自动关闭。",
        open="登录没有完成（退出码 {code}）。看一下上面的提示，然后按回车关闭这个窗口。",
    ),
    "en": dict(
        usage="Usage: python -m desk.signin <title> -- <sign-in command>",
        title="Research Desk · sign in",
        cli="this CLI",
        intro="Below runs this CLI's own sign-in. It opens the browser (or shows a link):\n"
              "sign in to your account there and allow access, then go back to the desk: it updates by itself.",
        folder="The sign-in is kept only in the desk's own folder: {folder}",
        mine="The {cli} on your own computer is not affected.",
        failed="Could not run the sign-in command: {err}",
        done="Signed in. This window closes in 3 seconds.",
        open="Sign-in did not finish (exit code {code}). Read the messages above, then press Enter to close this window.",
    ),
}


def _title(text: str) -> None:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(text)
        except (AttributeError, OSError):
            pass


def main(argv: list[str]) -> int:
    say = TEXT["en" if os.environ.get("RESEARCH_DESK_LANG") == "en" else "zh"]
    if "--" not in argv or argv.index("--") + 1 >= len(argv):
        print(say["usage"])
        return 2
    cut = argv.index("--")
    title, cmd = " ".join(argv[:cut]) or say["title"], argv[cut + 1:]
    folder = os.environ.get("RESEARCH_DESK_LOGIN_DIR", "")
    cli = os.environ.get("RESEARCH_DESK_LOGIN_CLI") or say["cli"]
    _title(title)
    print(title)
    print("=" * 48)
    print(say["intro"])
    if folder:
        print(say["folder"].format(folder=folder))
        print(say["mine"].format(cli=cli))
    print()
    sys.stdout.flush()
    try:
        code = subprocess.call(cmd)
    except OSError as exc:
        print(say["failed"].format(err=f"{type(exc).__name__}: {exc}"))
        code = 1
    except KeyboardInterrupt:
        code = 130
    print()
    if code == 0:
        print(say["done"])
        sys.stdout.flush()
        time.sleep(3)
        return 0
    print(say["open"].format(code=code))
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    return code or 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
