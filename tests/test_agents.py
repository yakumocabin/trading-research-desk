"""Offline tests for the desk's own Claude Code, Codex and Antigravity logins: agents.py, signin.py and their routes,
and the Antigravity source built on them (providers.py, quota.py).

No test starts claude, codex or agy: every process call is stubbed, and an unstubbed one fails the test."""
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from desk import agents, config, keystore, procs, providers, quota, signin

TOKEN = "sk-ant-oat01-unit-test-" + "2" * 24


class AgentsTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATA", tmp / "data"))
        self.enterContext(patch.object(config, "TOKEN_FILE", tmp / "token"))
        self.overrides = tmp / "config.toml"
        self.paths = "[paths]\nruns_dir = " + json.dumps(str(tmp / "runs")) + "\n"
        self.overrides.write_text(self.paths, encoding="utf-8")
        self.enterContext(patch.object(config, "CONFIG", self.overrides))
        config.settings.cache_clear()
        self.addCleanup(config.settings.cache_clear)
        for name in ("_STATUS", "_GEN", "_SIGNIN", "_GATES", "_MODELS", "_USAGE"):
            self.enterContext(patch.object(agents, name, {}))
        self.enterContext(patch.object(agents, "_PRUNED", [0.0]))
        self.enterContext(patch.object(providers, "find_agy_bin", return_value=None))  # never this computer's agy
        self.enterContext(patch.object(keystore, "_CACHE", {}))
        self.enterContext(patch.object(providers, "_CACHE", {}))
        self.enterContext(patch.object(providers, "_REGISTRY", {}))
        self.enterContext(patch.object(providers, "_FAILED", {}))
        self.enterContext(patch.dict(os.environ))
        for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
                    providers.CLAUDE_TOKEN_ENV, "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            os.environ.pop(var, None)
        self.enterContext(patch.object(procs, "run", side_effect=AssertionError("unexpected process")))
        self.enterContext(patch.object(procs, "talk", side_effect=AssertionError("unexpected process")))

    def app_server(self, replies):
        """A stand-in for `codex app-server`: records what the desk writes, answers with the given lines."""
        sent = io.BytesIO()

        @contextmanager
        def talk(args, *, env):
            self.talked = (args, env)
            yield Mock(stdin=sent, stdout=iter([json.dumps(r).encode() + b"\n" for r in replies]))
        return talk, sent

    def test_desk_folders_and_environment(self):
        claude, codex = agents.home("claude_cli"), agents.home("codex")
        root = config.DATA.resolve() / "agents"
        self.assertEqual((claude, codex), (root / "claude", root / "codex"))
        cfg = codex / "config.toml"
        self.assertIn('cli_auth_credentials_store = "auto"', cfg.read_text(encoding="utf-8"))
        self.assertFalse((claude / "config.toml").exists())
        base = {"PATH": "fixture", "CLAUDE_CONFIG_DIR": "elsewhere"}
        self.assertEqual(agents.env("claude_cli", base), {"PATH": "fixture", "CLAUDE_CONFIG_DIR": str(claude)})
        self.assertEqual(base["CLAUDE_CONFIG_DIR"], "elsewhere")  # the caller's dict is left alone
        self.assertEqual(agents.env("codex", {})["CODEX_HOME"], str(codex))
        self.assertEqual(agents.store_args(), ["-c", 'cli_auth_credentials_store="auto"'])
        # [agents] codex_credentials picks another store; anything else falls back to auto.
        for value, store in (("file", "file"), ("keyring", "keyring"), ("ephemeral", "auto")):
            self.overrides.write_text(self.paths + f'[agents]\ncodex_credentials = "{value}"\n', encoding="utf-8")
            config.settings.cache_clear()
            self.assertEqual(agents.store_args(), ["-c", f'cli_auth_credentials_store="{store}"'])
            agents.home("codex")
            self.assertIn(f'cli_auth_credentials_store = "{store}"', cfg.read_text(encoding="utf-8"))

    def test_claude_status_is_asked_in_the_desk_folder_and_cached(self):
        answers = [(1, {"loggedIn": False, "authMethod": "none"}),
                   (0, {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max",
                        "email": "fixture@example.test"})]
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            code, data = answers[min(len(calls), len(answers)) - 1]
            return Mock(returncode=code, stdout=json.dumps(data).encode(), stderr=b"")
        with patch.object(procs, "run", side_effect=run), patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fixture-key"}):
            out = agents.status("claude_cli", "claude-fixture")
            self.assertEqual(out, agents.signed_out())
            self.assertEqual(calls[0][0], ["claude-fixture", "auth", "status", "--json"])
            env = calls[0][1]["env"]
            self.assertEqual((env["CLAUDE_CONFIG_DIR"], "ANTHROPIC_API_KEY" in env), (str(agents.home("claude_cli")), False))
            self.assertIs(agents.status("claude_cli", "claude-fixture"), out)  # cached: no second process
            got = agents.status("claude_cli", "claude-fixture", refresh=True)
            self.assertEqual(got, dict(signed_in=True, method="Claude 订阅", plan="Claude Max",
                                       email="fixture@example.test", expires=None, error=None))
            self.assertEqual(len(calls), 2)
            agents.forget("claude_cli")
            agents.status("claude_cli", "claude-fixture")
            self.assertEqual(len(calls), 3)
        self.assertEqual(agents.status("claude_cli", None), agents.signed_out())  # no claude.exe: nothing to ask
        with patch.object(procs, "run", return_value=Mock(returncode=1, stdout=b"not json", stderr=b"")):
            bad = agents.status("claude_cli", "claude-fixture", refresh=True)
        self.assertEqual((bad["signed_in"], bad["error"]), (False, "没能查询 Claude 登录状态（JSONDecodeError）"))

        def racing(cmd, **kw):
            agents.forget("claude_cli")  # a sign-in finished while this check was running
            return Mock(returncode=1, stdout=b'{"loggedIn": false}', stderr=b"")
        with patch.object(procs, "run", side_effect=racing):
            agents.status("claude_cli", "claude-fixture", refresh=True)
        self.assertNotIn(("claude_cli", "claude-fixture"), agents._STATUS)  # its stale answer is not kept

    def test_codex_status_reads_the_account_from_the_app_server(self):
        account = {"type": "chatgpt", "email": "fixture@example.test", "planType": "pro"}
        talk, sent = self.app_server([{"id": 0, "result": {}}, {"method": "remoteControl/status/changed"},
                                      {"id": 1, "result": {"account": account, "requiresOpenaiAuth": True}}])
        with patch.object(procs, "talk", side_effect=talk), patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-key"}):
            got = agents.status("codex", "codex-fixture")
        self.assertEqual(got, dict(signed_in=True, method="ChatGPT 账户", plan="ChatGPT Pro",
                                   email="fixture@example.test", expires=None, error=None))
        args, env = self.talked
        self.assertEqual(args, ["codex-fixture", "app-server"])  # it reads the store from the desk's config.toml
        self.assertEqual((env["CODEX_HOME"], "OPENAI_API_KEY" in env), (str(agents.home("codex")), False))
        sent_lines = [json.loads(x) for x in sent.getvalue().decode().splitlines()]
        self.assertEqual([m["method"] for m in sent_lines], ["initialize", "initialized", "account/read"])
        talk, _ = self.app_server([{"id": 1, "result": {"account": None, "requiresOpenaiAuth": True}}])
        with patch.object(procs, "talk", side_effect=talk):
            self.assertEqual(agents.status("codex", "codex-fixture", refresh=True), agents.signed_out())
        # No usable answer from the app-server: `codex login status` still says whether there is a login.
        talk, _ = self.app_server([{"id": 1, "error": {"message": "unknown method"}}])
        with patch.object(procs, "talk", side_effect=talk), patch.object(procs, "run", return_value=Mock(
                returncode=0, stdout=b"Logged in using ChatGPT\n", stderr=b"")) as run:
            got = agents.status("codex", "codex-fixture", refresh=True)
        self.assertEqual((got["signed_in"], got["method"], got["email"]), (True, "ChatGPT 账户", None))
        self.assertEqual(run.call_args.args[0], ["codex-fixture", "login", "status"])
        with patch.object(procs, "talk", side_effect=OSError("no app-server")), patch.object(procs, "run", return_value=Mock(
                returncode=1, stdout=b"Not logged in\n", stderr=b"")):
            self.assertFalse(agents.status("codex", "codex-fixture", refresh=True)["signed_in"])

    def test_manual_command_for_your_own_terminal(self):
        cmd = agents.manual_command("codex", r"C:\Tools\it's\codex.cmd")
        self.assertTrue(cmd.startswith(f"$env:CODEX_HOME = '{agents.home('codex')}'; "))
        self.assertIn(r"& 'C:\Tools\it''s\codex.cmd' login;", cmd)  # PowerShell quoting
        self.assertTrue(cmd.endswith("Remove-Item Env:CODEX_HOME"))
        self.assertIn("& 'claude.exe' auth login --claudeai;", agents.manual_command("claude_cli", "claude.exe"))

    @unittest.skipUnless(os.name == "nt", "the sign-in window is a Windows console")
    def test_signin_window_and_its_state(self):
        changed = []
        self.enterContext(patch.object(agents, "_HOOKS", [changed.append]))
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(agents.subprocess, "Popen", return_value=proc) as popen:
            agents.start_signin("claude_cli", "claude-fixture")
            with self.assertRaisesRegex(agents.AgentError, "已经打开"):  # one window per CLI
                agents.start_signin("claude_cli", "claude-fixture")
        self.assertEqual(popen.call_count, 1)
        argv, kw = popen.call_args.args[0], popen.call_args.kwargs
        self.assertEqual(argv[1:3], ["-m", "desk.signin"])
        self.assertEqual(argv[argv.index("--") + 1:], ["claude-fixture", "auth", "login", "--claudeai"])
        self.assertEqual((kw["env"]["CLAUDE_CONFIG_DIR"], kw["cwd"]), (str(agents.home("claude_cli")), str(config.ROOT)))
        self.assertTrue(kw["creationflags"] & subprocess.CREATE_NEW_CONSOLE)
        self.assertEqual((agents.signin_state("claude_cli")["running"], changed), (True, []))
        agents._STATUS[("claude_cli", "claude-fixture")] = (time.monotonic(), agents.signed_out(), 0)
        proc.poll.return_value = 0  # the window closed after a good login
        state = agents.signin_state("claude_cli")
        self.assertEqual((state["running"], state["ok"]), (False, True))
        self.assertEqual(changed, ["claude_cli"])  # the rest of the desk hears about it once
        self.assertNotIn(("claude_cli", "claude-fixture"), agents._STATUS)  # and the login is asked again
        agents.signin_state("claude_cli")
        self.assertEqual(changed, ["claude_cli"])
        failed = Mock()
        failed.poll.return_value = 1
        with patch.object(agents.subprocess, "Popen", return_value=failed) as popen:
            agents.start_signin("codex", "codex-fixture")
        argv = popen.call_args.args[0]
        self.assertEqual(argv[argv.index("--") + 1:], ["codex-fixture", "login"])
        self.assertEqual(agents.signin_state("codex")["ok"], False)
        self.assertIsNone(agents.signin_state("antigravity"))
        with patch.object(agents.subprocess, "Popen", return_value=failed) as popen:
            agents.start_signin("antigravity", "agy-fixture")
        argv, env = popen.call_args.args[0], popen.call_args.kwargs["env"]
        self.assertEqual(argv[argv.index("--") + 1:], ["agy-fixture", "login"])
        home = str(agents.home("antigravity"))  # agy keeps the login under its home folder: the desk's
        self.assertEqual((env["USERPROFILE"], env["HOME"], env["RESEARCH_DESK_LOGIN_DIR"], env["RESEARCH_DESK_LOGIN_CLI"]),
                         (home, home, home, "Antigravity"))

    def test_logout_runs_the_cli_logout_in_the_desk_folder(self):
        changed, signed, calls = [], {"in": True}, []
        self.enterContext(patch.object(agents, "_HOOKS", [changed.append]))

        def run(cmd, **kw):
            calls.append((cmd, kw))
            if cmd[1:3] == ["auth", "logout"]:
                signed["in"] = False
                return Mock(returncode=0, stdout=b"", stderr=b"")
            return Mock(returncode=0 if signed["in"] else 1, stdout=json.dumps({"loggedIn": signed["in"]}).encode(),
                        stderr=b"")
        with patch.object(procs, "run", side_effect=run):
            self.assertEqual(agents.logout("claude_cli", "claude-fixture"),
                             (True, "研究台已退出 Claude Code 登录。你自己电脑上的 Claude Code 不受影响。"))
        self.assertEqual(calls[0][0], ["claude-fixture", "auth", "logout"])
        self.assertEqual(calls[0][1]["env"]["CLAUDE_CONFIG_DIR"], str(agents.home("claude_cli")))
        self.assertEqual(changed, ["claude_cli"])
        with patch.object(procs, "run", return_value=Mock(returncode=0, stdout=b'{"loggedIn": true}', stderr=b"")):
            self.assertEqual(agents.logout("claude_cli", "claude-fixture"), (False, "研究台没能退出 Claude Code 登录。"))
        talk, _ = self.app_server([{"id": 1, "result": {"account": None}}])
        with patch.object(procs, "run", return_value=Mock(returncode=0, stdout=b"", stderr=b"")) as run, \
                patch.object(procs, "talk", side_effect=talk):
            self.assertTrue(agents.logout("codex", "codex-fixture")[0])
        self.assertEqual(run.call_args.args[0], ["codex-fixture", "logout"])
        self.assertEqual(run.call_args.kwargs["env"]["CODEX_HOME"], str(agents.home("codex")))
        run, _ = self.agy()
        with patch.object(procs, "run", side_effect=run):
            self.assertEqual(agents.logout("antigravity", "agy-fixture"),
                             (True, "研究台已退出 Antigravity 登录。你自己电脑上的 Antigravity 不受影响。"))
        self.assertEqual([c[0] for c in self.agy_calls], [["agy-fixture", "logout"], ["agy-fixture", "login", "--status"]])
        self.assertEqual(self.agy_calls[0][1]["env"]["USERPROFILE"], str(agents.home("antigravity")))

    def test_login_routes(self):
        from desk import server
        signed = {"claude_cli": False, "codex": False, "antigravity": False}
        self.enterContext(patch.object(agents, "status", side_effect=lambda kind, binary, refresh=False: dict(
            agents.signed_out(), signed_in=bool(binary) and signed[kind])))
        self.enterContext(patch.object(providers.Provider, "binary", return_value="cli-fixture"))
        with patch.object(agents, "start_signin") as start:
            body = server.provider_login("claude_opus")
        start.assert_called_once_with("claude_cli", "cli-fixture")
        self.assertEqual((body["provider"]["login"]["cli"], "claude_fable" in body["shared"], "gpt_sol" in body["shared"]),
                         ("Claude Code", True, False))
        with patch.object(agents, "start_signin", side_effect=agents.AgentError("登录窗口已经打开")), \
                self.assertRaises(HTTPException) as err:
            server.provider_login("claude_opus")
        self.assertEqual((err.exception.status_code, err.exception.detail), (409, "登录窗口已经打开"))
        with patch.object(agents, "start_signin") as start:
            body = server.provider_login("gemini_hydrogen")
        start.assert_called_once_with("antigravity", "cli-fixture")
        self.assertEqual((body["provider"]["login"]["account"], "gemini_hydrogen_web" in body["shared"],
                          "gemini_api" in body["shared"]), ("Google", True, False))
        for pid, code in (("deepseek", 422), ("gemini_api", 422), ("unknown", 404)):  # API sources have no desk login
            for route in (server.provider_login, server.provider_login_state, server.provider_logout):
                with self.assertRaises(HTTPException) as err:
                    route(pid)
                self.assertEqual(err.exception.status_code, code)
        # Logout signs the desk out of its own login when there is one...
        signed["claude_cli"] = True
        keystore.save(providers.CLAUDE_TOKEN_ENV, TOKEN)
        with patch.object(agents, "logout", return_value=(True, "研究台已退出 Claude Code 登录。")) as out:
            body = server.provider_logout("claude_opus")
        out.assert_called_once_with("claude_cli", "cli-fixture")
        self.assertEqual((body["ok"], keystore.get(providers.CLAUDE_TOKEN_ENV)), (True, TOKEN))
        # ...and otherwise deletes the old saved token that Claude was running on.
        signed["claude_cli"] = False
        with patch.object(agents, "logout") as out:
            body = server.provider_logout("claude_opus")
        out.assert_not_called()
        self.assertEqual((body["ok"], body["message"], keystore.get(providers.CLAUDE_TOKEN_ENV)),
                         (True, "已删除旧的登录令牌。", None))
        self.assertEqual(server.provider_logout("gpt_sol")["message"], "研究台本来就没有登录。")
        login = server.provider_login_state("gpt_sol")["provider"]["login"]
        self.assertEqual((login["account"], login["signed_in"], login["legacy"]), ("ChatGPT", False, None))
        self.assertIn("$env:CODEX_HOME", login["command"])

    def test_signin_window_script(self):
        self.enterContext(patch.object(signin, "_title"))  # leave the test runner's console title alone
        with patch.object(signin.subprocess, "call", return_value=0) as call, patch.object(signin.time, "sleep") as nap, \
                patch("builtins.input") as typed, patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(signin.main(["研究台 · 登录 Codex", "--", "codex-fixture", "login"]), 0)
        call.assert_called_once_with(["codex-fixture", "login"])
        nap.assert_called_once_with(3)
        typed.assert_not_called()
        self.assertIn("登录完成", out.getvalue())
        with patch.object(signin.subprocess, "call", return_value=1), patch.object(signin.time, "sleep"), \
                patch("builtins.input", return_value="") as typed, patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(signin.main(["t", "--", "codex-fixture", "login"]), 1)
        typed.assert_called_once()  # a failed login waits, so you can read why
        self.assertIn("退出码 1", out.getvalue())
        with patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(signin.main(["no command"]), 2)
        folder = r"D:\desk\data\agents\antigravity"
        with patch.dict(os.environ, {"RESEARCH_DESK_LOGIN_DIR": folder, "RESEARCH_DESK_LOGIN_CLI": "Antigravity"}), \
                patch.object(signin.subprocess, "call", return_value=0), patch.object(signin.time, "sleep"), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            signin.main(["t", "--", "agy-fixture", "login"])
        self.assertIn("研究台自己的文件夹里：" + folder, out.getvalue())
        self.assertIn("你自己电脑上的 Antigravity 不受影响", out.getvalue())

    # ------------------------------------------------------------------------------------------------ Antigravity
    def agy(self, signed_in=True, models=b"", usage=None):
        """A stand-in for agy: answers login --status, models, usage --json and logout, and records each command."""
        self.agy_calls, state = [], {"in": signed_in}

        def run(cmd, **kw):
            self.agy_calls.append((cmd, kw))
            args = cmd[1:]
            if args == ["login", "--status"]:
                if state["in"]:
                    return Mock(returncode=0, stdout=b"Signed in as fixture@example.test (Google OAuth).\n", stderr=b"")
                return Mock(returncode=1, stdout=b"", stderr=b"Error: not signed in; run 'agy.exe login' to sign in\n")
            if args == ["models"]:
                return Mock(returncode=0, stdout=b"Fetching available models...\n" + models, stderr=b"")
            if args == ["usage", "--json"]:
                return Mock(returncode=0, stdout=json.dumps(usage or {}).encode(), stderr=b"")
            if args == ["logout"]:
                state["in"] = False
                return Mock(returncode=0, stdout=b"", stderr=b"")
            raise AssertionError(f"unexpected agy command: {args}")
        return run, state

    def test_antigravity_folder_agents_and_environment(self):
        folder = agents.home("antigravity")
        self.assertEqual(folder, config.DATA.resolve() / "agents" / "antigravity")
        defs = folder / ".gemini" / "config" / "agents"
        plain = (defs / "research-desk.md").read_text(encoding="utf-8")
        web = (defs / "research-desk-web.md").read_text(encoding="utf-8")
        self.assertIn("\nname: research-desk\n", plain)
        self.assertIn("\ntools: []\n", plain)
        self.assertIn("\ntools:\n  - search_web\nmainAgent: true\n", web)  # web search, and no other tool
        for text in (plain, web):
            head = text.split("---")[1]
            self.assertIn('commandExecutionPolicy: "off"', head)
            desc = next(line for line in head.splitlines() if line.startswith("description: "))
            self.assertTrue(json.loads(desc[len("description: "):]))  # quoted: no colon in it can break the YAML
        cfg = json.loads((folder / ".research-desk" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual((cfg["toolPermission"], cfg["allowNonWorkspaceAccess"]), ("strict", False))
        self.assertLessEqual({"read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "mcp(*)"},
                             set(cfg["permissions"]["deny"]))
        with patch.object(Path, "write_text") as wrote:  # nothing is written again while it says the same
            agents.home("antigravity")
        wrote.assert_not_called()
        base = {"PATH": "fixture", "USERPROFILE": r"C:\Users\someone", "HOME": "elsewhere"}
        self.assertEqual(agents.env("antigravity", base),
                         {"PATH": "fixture", "USERPROFILE": str(folder), "HOME": str(folder)})
        self.assertEqual(base["USERPROFILE"], r"C:\Users\someone")  # the caller's dict is left alone
        settings_file = str(folder / ".research-desk" / "settings.json")
        self.assertEqual(agents.agy_args(False), ["--agent", "research-desk", "--settings", settings_file])
        self.assertEqual(agents.agy_args(True), ["--agent", "research-desk-web", "--settings", settings_file])
        # Your own PowerShell window gets its USERPROFILE back afterwards, whatever happens.
        self.assertEqual(agents.manual_command("antigravity", r"C:\Tools\it's\agy.exe"),
                         f"$h = $env:USERPROFILE; try {{ $env:USERPROFILE = '{folder}'; & 'C:\\Tools\\it''s\\agy.exe' "
                         "login } finally { $env:USERPROFILE = $h }")

    def test_antigravity_status_models_and_quota(self):
        from desk import server
        models = b"gemini-4-hydrogen-high\tGemini 4 Hydrogen (High)\ngemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)\n"
        usage = {"conversation_id": "", "status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
            {"name": "Claude Models", "buckets": [
                {"id": "claude-weekly", "window": "weekly", "remaining_fraction": 0.1, "reset_time": "2026-12-20T00:00:00Z"}]},
            {"name": "Gemini Models", "description": "Models within this group: Gemini 4 Hydrogen", "buckets": [
                {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "window": "weekly", "remaining_fraction": 0.4,
                 "reset_time": "2026-12-19T18:36:53Z"}]}]}}}
        run, state = self.agy(signed_in=False, models=models, usage=usage)
        with patch.object(procs, "run", side_effect=run), patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-key"}):
            self.assertEqual(agents.status("antigravity", "agy-fixture"), agents.signed_out())
            self.assertIsNone(agents.usage("agy-fixture"))  # not signed in: agy is not asked
            self.assertEqual([c[0][1:] for c in self.agy_calls], [["login", "--status"]])
            env, home = self.agy_calls[0][1]["env"], str(agents.home("antigravity"))
            self.assertEqual((env["USERPROFILE"], env["HOME"], "GEMINI_API_KEY" in env), (home, home, False))
            state["in"] = True  # the login window closed
            agents.forget("antigravity")
            self.assertEqual(agents.status("antigravity", "agy-fixture"), dict(
                signed_in=True, method="Google 账户", plan=None, email="fixture@example.test", expires=None, error=None,
                models=["gemini-4-hydrogen-high", "gemini-4-hydrogen-low"]))
            agents.status("antigravity", "agy-fixture", refresh=True)  # the models are kept longer than the login
            asked = lambda: [c[0][1:] for c in self.agy_calls]
            self.assertEqual(asked().count(["models"]), 1)
            got = agents.usage("agy-fixture")
            self.assertEqual((len(got["groups"]), bool(got["updated"])), (2, True))
            self.assertIs(agents.usage("agy-fixture"), got)  # kept for a while: the panel asks every minute
            agents.usage_changed()  # a desk call used some
            agents.usage("agy-fixture")
            self.assertEqual(asked().count(["usage", "--json"]), 2)
        row = quota.gemini_quota(got)  # the Gemini group's limit, not the other vendors' Antigravity also offers
        self.assertEqual((row["five_hour"], row["week"]["left"], row["updated"]), (None, .4, got["updated"]))
        self.assertTrue(row["week"]["resets_at"].startswith("2026-12-"))
        rows = quota.vendors(["gemini", "deepseek"], providers.VENDORS, gemini=got)
        self.assertEqual((rows[0]["source"], rows[0]["week"]["left"], rows[1]["source"]),
                         ("来自研究台的 Antigravity 登录", .4, "厂商未提供"))
        self.assertEqual(quota.vendors(["gemini"], {})[0]["source"], "厂商未提供")
        self.assertEqual(quota.gemini_quota({"groups": [{"name": "Gemini", "buckets": [{"window": "daily"}]}]}),
                         {"five_hour": None, "week": None, "updated": None})
        self.assertIsNone(providers.gemini_usage())  # no agy on this computer (find_agy_bin is stubbed)
        with patch.object(providers.Provider, "binary", return_value="agy-fixture"), \
                patch.object(agents, "usage", return_value=got) as asked_usage:
            self.assertIs(providers.gemini_usage(), got)
        asked_usage.assert_called_once_with("agy-fixture")
        with patch.object(server, "gemini_usage", return_value=got), \
                patch.object(quota, "codex_quota", return_value={"five_hour": None, "week": None, "updated": None}):
            body = server.quota_info()
        self.assertEqual(next(r for r in body["vendors"] if r["vendor"] == "gemini")["week"]["left"], .4)

    def test_antigravity_call(self):
        """A desk call through agy: the prompt on stdin as one JSON line, the desk's agent and settings, the model named
        with its effort level, and the conversation agy keeps of the run deleted afterwards."""
        plain = providers.Provider("g", {"kind": "antigravity", "model": "gemini-4-hydrogen"})
        web = providers.Provider("w", {"kind": "antigravity", "model": "gemini-4-hydrogen", "web": True, "reasoning": "low"})
        self.assertEqual((plain.agent, plain.managed, plain.vendor, plain.efforts),
                         (True, True, "gemini", ["low", "medium", "high", "xhigh"]))
        run_id = "4c97c048-90cb-4b47-a954-974887ba8480"
        data = agents.home("antigravity") / ".gemini" / "antigravity-cli"
        for f in (f"conversations/{run_id}.db", f"conversations/{run_id}.db-wal", f"brain/{run_id}/notes.md",
                  "conversations/0e5f6a7b-other.db"):
            (data / f).parent.mkdir(parents=True, exist_ok=True)
            (data / f).write_text("x", encoding="utf-8")
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            out = [{"event": "init", "conversation_id": run_id, "init": {"model": cmd[cmd.index("--model") + 1]}},
                   {"event": "step_update", "step_update": {"state": "DONE", "step_type": "agent_response"}},
                   {"event": "result", "result": {"conversation_id": run_id, "status": "SUCCESS", "response": " 好的 ",
                                                  "usage": {"input_tokens": 11000}}}]
            return Mock(returncode=0, stdout="".join(json.dumps(e) + "\n" for e in out).encode(), stderr=b"")
        signed = dict(agents.signed_out(), signed_in=True,
                      models=["gemini-4-hydrogen-high", "gemini-4-hydrogen-low", "gemini-4-hydrogen-xhigh"])
        with patch.object(procs, "run", side_effect=run), patch.object(agents, "status", return_value=signed), \
                patch.object(providers.Provider, "binary", return_value="agy-fixture"):
            self.assertEqual(plain.complete("问题", system="规则", effort="max"), "好的")
            self.assertEqual((plain.complete("问题"), web.complete("问题")), ("好的", "好的"))
            with patch.object(agents, "status", return_value=dict(signed, models=["gemini-4-hydrogen"])):
                plain.complete("问题", effort="low")  # a model listed without levels goes by its own name
        cmd, kw = calls[0]
        self.assertEqual(cmd[:5], ["agy-fixture", "--input-format", "stream-json", "--output-format", "stream-json"])
        self.assertEqual([c[c.index("--model") + 1] for c, _ in calls],
                         ["gemini-4-hydrogen-xhigh", "gemini-4-hydrogen-high", "gemini-4-hydrogen-low", "gemini-4-hydrogen"])
        self.assertEqual([c[c.index("--agent") + 1] for c, _ in calls[:3]], ["research-desk", "research-desk", "research-desk-web"])
        self.assertIn("--disable-slash-commands", cmd)
        self.assertEqual(cmd[cmd.index("--settings") + 1], str(agents.home("antigravity") / ".research-desk" / "settings.json"))
        sent = kw["input"].decode("utf-8")
        self.assertEqual((sent.count("\n"), json.loads(sent)), (1, {"event": "user", "message": {"content": "规则\n\n问题"}}))
        self.assertEqual(kw["env"]["USERPROFILE"], str(agents.home("antigravity")))
        self.assertNotEqual(Path(kw["cwd"]).resolve(), agents.home("antigravity"))  # an empty folder, not the login's
        self.assertEqual(list((data / "conversations").glob(run_id + "*")) + list((data / "brain").glob(run_id)), [])
        self.assertTrue((data / "conversations" / "0e5f6a7b-other.db").exists())

    def test_antigravity_errors_and_test_button(self):
        self.enterContext(patch.object(providers.Provider, "binary", return_value="agy-fixture"))
        pool = providers.registry()
        plain, web = pool["gemini_hydrogen"], pool["gemini_hydrogen_web"]
        signed = dict(agents.signed_out(), signed_in=True, models=["gemini-4-hydrogen-low", "gemini-4-hydrogen-high"])
        self.enterContext(patch.object(agents, "status", return_value=signed))
        login = plain.describe()["login"]
        self.assertEqual((login["cli"], login["account"], "$env:USERPROFILE" in login["command"]), ("Antigravity", "Google", True))

        def failing(error):
            result = {"event": "result", "result": {"conversation_id": "", "status": "ERROR", "response": "", "error": error}}
            return Mock(returncode=1, stdout=(json.dumps(result) + "\n").encode(),
                        stderr=b"Authentication required. Please visit the URL to log in: https://accounts.example.test/x")
        with patch.object(procs, "run", return_value=failing("RESOURCE_EXHAUSTED: weekly limit reached")):
            got = plain.check_login()
        self.assertEqual((got["ok"], got["message"]), (False, "登录有效，但额度暂时用完了：RESOURCE_EXHAUSTED: weekly limit reached"))
        self.assertTrue(plain.available()[0] and web.available()[0])  # temporary: nothing is marked
        with patch.object(procs, "run", return_value=failing('invalid model selection (--model "gemini-4-hydrogen-low")')):
            plain.check_login()
        self.assertEqual((plain.available()[0], web.available()[0]), (False, True))  # this model only
        with patch.object(procs, "run", return_value=failing("authentication failed or timed out")):
            got = web.check_login()
        self.assertIn("authentication failed or timed out", got["message"])
        self.assertNotIn("accounts.example.test", got["message"])  # agy's own words, not its login link
        self.assertEqual((plain.available()[0], web.available()[0]), (False, False))  # the desk's one login
        ok = {"event": "result", "result": {"conversation_id": "", "status": "SUCCESS", "response": "OK"}}
        with patch.object(procs, "run", return_value=Mock(returncode=0, stdout=(json.dumps(ok) + "\n").encode(),
                                                          stderr=b"")) as call:
            self.assertEqual(web.check_login()["message"], "登录有效，Gemini 4 Hydrogen · 联网 可以使用。")
        self.assertIn("gemini-4-hydrogen-low", call.call_args.args[0])  # the test runs at the lowest level
        self.assertTrue(plain.available()[0] and web.available()[0])
        # The desk's account cannot use this model at all (`agy models` lists others).
        with patch.object(agents, "status", return_value=dict(signed, models=["gemini-4-neon-high", "gemini-4-neon-low"])):
            ok_, why = plain.available()
        self.assertEqual((ok_, "用不了 gemini-4-hydrogen" in why, "gemini-4-neon" in why), (False, True, True))
        with patch.object(agents, "status", return_value=agents.signed_out()):  # nothing runs without a login
            self.assertEqual(plain.check_login()["message"], "研究台还没有登录 Antigravity：在「模型来源」页点「登录」。")

    def test_antigravity_cleanup(self):
        data = agents.home("antigravity") / ".gemini" / "antigravity-cli"
        made = {}
        for f in ("conversations/a1b2c3d4-old.db", "brain/a1b2c3d4-old/notes.md", "log/cli-old.log", "implicit/old.pb",
                  "conversations/e5f6a7b8-new.db", "log/cli-new.log", "settings.json"):
            made[f] = data / f
            made[f].parent.mkdir(parents=True, exist_ok=True)
            made[f].write_text("x", encoding="utf-8")
        old = time.time() - 3 * 86400
        for f in ("conversations/a1b2c3d4-old.db", "brain/a1b2c3d4-old", "log/cli-old.log", "implicit/old.pb"):
            os.utime(data / f, (old, old))
        agents.prune()  # what desk calls left there for more than a day
        self.assertEqual(sorted(f for f, path in made.items() if path.exists()),
                         ["conversations/e5f6a7b8-new.db", "log/cli-new.log", "settings.json"])
        late = data / "log" / "cli-old2.log"
        late.write_text("x", encoding="utf-8")
        os.utime(late, (old, old))
        agents.prune()  # at most once an hour
        self.assertTrue(late.exists())
        for bad in ("", None, "../settings", "..", "a" * 80, "e5f6a7b8-new/../../settings"):
            agents.drop_conversation(bad)
        self.assertTrue(made["conversations/e5f6a7b8-new.db"].exists() and made["settings.json"].exists())
        agents.drop_conversation("e5f6a7b8-new")
        self.assertFalse(made["conversations/e5f6a7b8-new.db"].exists())


if __name__ == "__main__":
    unittest.main()
