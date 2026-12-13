"""Offline tests for UI-managed model credentials and provider routes."""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from desk import agents, config, keystore, providers


ENV = "DEEPSEEK_API_KEY"
KEY = "sk-unit-test-" + "0" * 24
ENV_KEY = "sk-unit-test-" + "1" * 24


def response(data):
    return io.BytesIO(json.dumps(data).encode())


class KeystoreTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATA", tmp / "data"))
        self.enterContext(patch.object(config, "TOKEN_FILE", tmp / "token"))
        overrides = tmp / "config.toml"
        overrides.write_text("[paths]\nruns_dir = " + json.dumps(str(tmp / "runs")), encoding="utf-8")
        self.enterContext(patch.object(config, "CONFIG", overrides))
        config.settings.cache_clear()
        self.addCleanup(config.settings.cache_clear)
        self.enterContext(patch.object(keystore, "_CACHE", {}))
        self.enterContext(patch.object(providers, "_CACHE", {}))
        self.enterContext(patch.object(providers, "_REGISTRY", {}))
        self.enterContext(patch.object(providers, "_FAILED", {}))
        # The desk's own CLI logins (agents.py), stubbed: no test starts claude or codex to ask.
        self.login = {"claude_cli": False, "codex": False, "antigravity": False}
        self.enterContext(patch.object(providers, "find_agy_bin", return_value=None))  # never this computer's agy
        self.enterContext(patch.object(agents, "status", side_effect=lambda kind, binary, refresh=False: dict(
            agents.signed_out(), signed_in=bool(binary) and self.login[kind])))
        self.enterContext(patch.object(agents, "_SIGNIN", {}))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(ENV, None)
        self.open = self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected request")))
        self.file = config.DATA / "model_keys.json"
        self.provider = providers.registry()["deepseek"]

    def reply(self, data):
        self.open.side_effect = None
        self.open.return_value = response(data)

    def test_round_trip_and_cache(self):
        original = os.environ.copy()
        status = keystore.save(ENV, KEY)
        self.assertTrue(os.environ == original)
        self.assertTrue(KEY not in self.file.read_text(encoding="utf-8"))
        doc = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["keys"][ENV]["enc"], "dpapi" if os.name == "nt" else "plain")
        if os.name != "nt":
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertTrue(status["saved_at"])
        self.assertEqual(status, dict(env=ENV, set=True, source="saved", tail="0000",
                                      saved_at=doc["keys"][ENV]["saved_at"], error=None))
        keystore._CACHE.clear()
        with patch.object(keystore, "_decode", wraps=keystore._decode) as decode:
            self.assertTrue(keystore.get(ENV) == KEY)
            self.assertEqual(keystore.status(ENV), status)
            self.assertEqual(decode.call_count, 1)
        self.assertIsNone(keystore.save(ENV, "test-key")["tail"])

    def test_precedence_and_delete(self):
        os.environ[ENV] = "  " + ENV_KEY + "  "
        keystore.save(ENV, KEY)
        self.assertTrue(keystore.get(ENV) == KEY)
        self.assertTrue(os.environ[ENV] == "  " + ENV_KEY + "  ")
        self.assertEqual(keystore.delete(ENV), dict(env=ENV, set=True, source="env", tail="1111",
                                                   saved_at=None, error=None))
        self.assertTrue(keystore.get(ENV) == ENV_KEY)
        os.environ[ENV] = " "
        self.assertIsNone(keystore.get(ENV))
        self.assertEqual(keystore.delete(ENV), dict(env=ENV, set=False, source=None, tail=None,
                                                   saved_at=None, error=None))

    def test_clean_and_validate_env(self):
        self.assertTrue(keystore.clean(" \t" + KEY[:5] + "\u200b\u200c\u200d\u2060\ufeff" + KEY[5:] + "\n") == KEY)
        for value, message in [
            ("rd_unit-test", "这是研究台的访问令牌（rd_ 开头），不是模型的 API 密钥。"),
            ("test test", "密钥里有空格、换行或中文字符，请重新复制一次。"),
            ("test\ntest", "密钥里有空格、换行或中文字符，请重新复制一次。"),
            ("test中文test", "密钥里有空格、换行或中文字符，请重新复制一次。"),
            ("short", "密钥长度不对，请确认复制完整。"),
            ("0" * 513, "密钥长度不对，请确认复制完整。"),
        ]:
            with self.assertRaises(ValueError) as raised:
                keystore.clean(value)
            self.assertEqual(str(raised.exception), message)
        for name in ("ab", "AB", "API-KEY", "A" * 65, "ABC\n"):
            with self.assertRaises(ValueError):
                keystore.save(name, KEY)
        self.assertFalse(self.file.exists())

    def test_undecryptable_entry(self):
        keystore.save(ENV, KEY)
        doc = json.loads(self.file.read_text(encoding="utf-8"))
        doc["keys"][ENV].update(enc="dpapi", data="VGVzdA==")
        self.file.write_text(json.dumps(doc), encoding="utf-8")
        self.assertIsNone(keystore.get(ENV))
        os.environ[ENV] = ENV_KEY
        self.assertTrue(keystore.get(ENV) == ENV_KEY)
        self.assertEqual(keystore.status(ENV), dict(env=ENV, set=True, source="env", tail="1111", saved_at=None,
                         error="已保存的密钥无法解密（可能换了 Windows 用户），请重新填写。"))

    def test_damaged_file_is_kept_aside_on_save(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{not json", encoding="utf-8")
        self.assertEqual(keystore.status(ENV)["error"], "已保存的密钥无法解密（可能换了 Windows 用户），请重新填写。")
        self.assertTrue(keystore.save(ENV, KEY)["set"])
        self.assertTrue(keystore.get(ENV) == KEY)
        aside = [f for f in self.file.parent.iterdir() if f.name.startswith("model_keys.unreadable-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual(aside[0].read_text(encoding="utf-8"), "{not json")

    def test_concurrent_saves_and_failed_replace(self):
        names = ["UNIT_KEY_" + str(i) for i in range(6)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda name: keystore.save(name, KEY), names))
        with patch.object(os, "replace", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                keystore.save(names[0], ENV_KEY)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertTrue(all(keystore.get(name) == KEY for name in names))

    def test_api_availability_and_completion(self):
        p = self.provider
        pro = providers.registry()["deepseek_pro"]
        self.assertFalse(p.available()[0])
        keystore.save(ENV, KEY)
        providers.key_changed(ENV)
        self.assertTrue(pro.available()[0])
        self.assertTrue(p.available()[0])
        self.reply({"choices": [{"message": {"content": "ok"}}]})
        with patch.dict(p.cfg, reasoning="high"):
            self.assertEqual(p.complete("hello"), "ok")
        req = self.open.call_args.args[0]
        self.assertTrue(req.get_header("Authorization") == "Bearer " + KEY)
        self.assertEqual(json.loads(req.data)["reasoning_effort"], "high")
        for content in ("", None):
            self.reply({"choices": [{"message": {"content": content, "reasoning_content": "fixture"}}]})
            with self.assertRaises(providers.ProviderError) as raised:
                p.complete("hello")
            self.assertEqual(str(raised.exception), p.label + " 没有返回正文")
        keystore.delete(ENV)
        providers.key_changed(ENV)
        self.assertFalse(p.available()[0])
        self.assertFalse(pro.available()[0])

    def test_check_key_models(self):
        p = self.provider
        self.assertEqual(p.check_key(), dict(ok=False, message="还没有填写密钥。", models=[]))
        self.open.assert_not_called()
        keystore.save(ENV, KEY)
        models = ["model-" + str(i) for i in range(22)]
        self.reply({"data": [{"id": m} for m in models + [p.model]]})
        self.assertEqual(p.check_key(), dict(ok=True, message=f"密钥有效，{p.model} 可以使用。", models=models[:20]))
        req = self.open.call_args.args[0]
        self.assertEqual((req.full_url, req.get_method(), req.data, self.open.call_args.kwargs["timeout"]),
                         ("https://api.deepseek.com/models", "GET", None, 20))
        self.assertTrue(req.get_header("Authorization") == "Bearer " + KEY)
        self.reply({"data": [{"id": m} for m in models]})
        result = p.check_key()
        self.assertFalse(result["ok"])
        self.assertEqual(result["message"], f"密钥有效，但模型 {p.model} 不在可用列表里（可用：{'、'.join(models[:8])}）。")
        self.reply({"data": []})
        self.assertTrue(p.check_key()["ok"])

    def test_failed_test_makes_sources_unavailable(self):
        flash, pro = self.provider, providers.registry()["deepseek_pro"]
        keystore.save(ENV, KEY)
        providers.key_changed(ENV)
        self.assertTrue(flash.available()[0] and pro.available()[0])
        # A rejected key fails both sources that share it, with the reason as the status.
        self.open.side_effect = urllib.error.HTTPError("https://unit.test", 401, "", {}, response({"error": {"message": "bad"}}))
        flash.check_key()
        for p in (flash, pro):
            ok, why = p.available()
            self.assertFalse(ok)
            self.assertTrue(why.startswith("密钥无效或没有权限（HTTP 401）"))
        # Network trouble proves nothing either way.
        self.open.side_effect = urllib.error.URLError("down")
        pro.check_key()
        self.assertFalse(flash.available()[0])
        # The key works after all, but the Pro model has been retired: only Pro stays unavailable.
        self.reply({"data": [{"id": flash.model}]})
        pro.check_key()
        self.assertTrue(flash.available()[0])
        ok, why = pro.available()
        self.assertFalse(ok)
        self.assertIn(f"模型 {pro.model} 不在可用列表里", why)
        self.reply({"data": [{"id": flash.model}, {"id": pro.model}]})
        pro.check_key()
        self.assertTrue(pro.available()[0])
        # A new key clears what the old key's test showed.
        self.open.side_effect = urllib.error.HTTPError("https://unit.test", 403, "", {}, response({}))
        flash.check_key()
        self.assertFalse(pro.available()[0])
        keystore.save(ENV, ENV_KEY)
        providers.key_changed(ENV)
        self.assertTrue(flash.available()[0] and pro.available()[0])

    def test_claude_legacy_token_until_the_desk_signs_in(self):
        reg = providers.registry()
        opus, fable, codex = reg["claude_opus"], reg["claude_fable"], reg["gpt_sol"]
        env, good = providers.CLAUDE_TOKEN_ENV, "sk-ant-oat01-unit-test-" + "0" * 24
        claude_home, codex_home = str(config.DATA.resolve() / "agents" / "claude"), str(config.DATA.resolve() / "agents" / "codex")
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            ok = (kw.get("env") or {}).get(env) == good or self.login["claude_cli"]
            line = {"type": "result", "is_error": not ok,
                    "result": "OK" if ok else "Invalid API key · Please run /login"}
            return Mock(returncode=0 if ok else 1, stdout=json.dumps(line).encode() + b"\n", stderr=b"")

        with patch.object(providers.Provider, "binary", return_value="claude-fixture"), \
                patch.object(providers.procs, "run", side_effect=run), \
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fixture-anthropic", "OPENAI_API_KEY": "fixture-openai",
                                        "DEEPSEEK_API_KEY": "fixture-deepseek"}):
            self.assertEqual(opus.available(), (False, opus.how_to_enable))
            d = opus.describe()
            self.assertEqual((d["key"], d["login"]["using"], d["login"]["legacy"], d["login"]["signed_in"]),
                             (None, None, None, False))
            self.assertEqual(opus.check_login()["message"], "研究台还没有登录 Claude Code：在「模型来源」页点「登录」。")
            self.assertEqual(calls, [])  # nothing to test yet: no model call
            # A token saved the old way (claude setup-token) keeps working until the desk has its own login.
            keystore.save(env, good)
            providers.key_changed(env)
            self.assertEqual(opus.available(), (True, "可用（旧令牌）"))
            login = opus.describe()["login"]
            self.assertEqual((login["using"], login["legacy"]["source"], login["legacy"]["tail"]), ("legacy", "saved", good[-4:]))
            self.assertEqual(opus.complete("hi"), "OK")
            child = calls[-1][1]["env"]
            # Only this child gets the token; Claude runs against the desk's own folder and never sees an API key.
            self.assertEqual((child[env] == good, child["CLAUDE_CONFIG_DIR"], "ANTHROPIC_API_KEY" in child),
                             (True, claude_home, False))
            self.assertNotIn(env, os.environ)
            with self.assertRaises(providers.ProviderError):
                codex._cli("codex-fixture", "x", "", None, None)
            codex_env = calls[-1][1]["env"]
            # Codex gets neither the Claude token nor any API key, its own included: only the desk's Codex login.
            self.assertEqual((env in codex_env, "DEEPSEEK_API_KEY" in codex_env, "OPENAI_API_KEY" in codex_env,
                              codex_env["CODEX_HOME"]), (False, False, False, codex_home))
            self.assertIn('cli_auth_credentials_store="auto"', calls[-1][0])
            self.assertEqual(opus.check_login(), dict(ok=True, message="旧令牌有效，Claude Opus 5.5 可以使用。", models=[]))
            self.assertEqual(calls[-1][0][calls[-1][0].index("--effort") + 1], "low")  # the test costs a sliver
            # A rejected token: Claude's own error text is kept, and every Claude source is marked unusable.
            keystore.save(env, good[:-1] + "1")
            providers.key_changed(env)
            result = opus.check_login()
            self.assertFalse(result["ok"])
            self.assertEqual(result["message"], "旧令牌无效或已过期：Invalid API key · Please run /login")
            self.assertFalse(fable.available()[0])
            self.assertTrue(codex.name not in providers._FAILED)
            # The desk signs in to Claude Code: the old token is no longer handed to Claude, and the marks go.
            self.login["claude_cli"] = True
            agents._changed("claude_cli")
            self.assertEqual(fable.available(), (True, "可用"))
            self.assertEqual(opus.complete("hi"), "OK")
            self.assertNotIn(env, calls[-1][1]["env"])
            self.assertEqual(opus.check_login()["message"], "登录有效，Claude Opus 5.5 可以使用。")
            self.assertEqual(opus.describe()["login"]["using"], "desk")
        from desk import server
        with self.assertRaises(HTTPException) as err:  # new tokens are no longer taken
            server.put_provider_key("claude_fable", server.ProviderKey(key=good))
        self.assertEqual(err.exception.status_code, 422)
        body = server.delete_provider_key("claude_fable")  # the old one may be deleted
        self.assertIsNone(keystore.get(env))
        self.assertIn("claude_opus", body["shared"])
        self.assertNotIn("gpt_sol", body["shared"])

    def test_claude_model_outside_subscription(self):
        reg = providers.registry()
        fable, opus, sonnet = reg["claude_fable"], reg["claude_opus"], reg["claude_sonnet"]
        replies = {"claude-fable-5-2": "Fable 5.2 requires usage credits. Switch to another model, or manage usage "
                                       "credits at https://claude.ai/settings/usage?from=cc_cli_limit_message, to continue.",
                   "claude-sonnet-5-5": "Claude AI usage limit reached. Your limit will reset at 5pm."}

        def run(cmd, **kw):
            said = replies.get(cmd[cmd.index("--model") + 1])
            line = {"type": "result", "is_error": bool(said), "result": said or "OK"}
            return Mock(returncode=1 if said else 0, stdout=json.dumps(line).encode() + b"\n", stderr=b"")

        self.login["claude_cli"] = True
        with patch.object(providers.Provider, "binary", return_value="claude-fixture"), \
                patch.object(providers.procs, "run", side_effect=run):
            result = fable.check_login()
            self.assertFalse(result["ok"])
            self.assertTrue(result["message"].startswith("登录有效，但 Claude Fable 5.2 要用另外购买的用量额度"))
            # Only the model billed outside the subscription is unusable; the login itself is fine.
            self.assertFalse(fable.available()[0])
            self.assertTrue(opus.available()[0])
            self.assertTrue(opus.check_login()["ok"])
            self.assertFalse(fable.available()[0])  # a passing test on another model does not clear it
            limited = sonnet.check_login()
            self.assertEqual(limited["message"], "登录有效，但额度暂时用完了：Claude AI usage limit reached. "
                                                 "Your limit will reset at 5pm.")
            self.assertTrue(sonnet.available()[0])  # a used-up quota is temporary: nothing is marked
            agents._changed("claude_cli")  # signing in again (another account, say) clears the mark
            self.assertTrue(fable.available()[0])

    def test_check_anthropic(self):
        p = providers.registry()["claude_api_opus"]
        keystore.save(p.key_env, KEY)
        for overrides, base in [({}, "https://api.anthropic.com"), ({"base_url": "https://unit.test/v1/"}, "https://unit.test")]:
            with patch.dict(p.cfg, overrides):
                self.reply({"data": [{"id": p.model}]})
                self.assertTrue(p.check_key()["ok"])
                req = self.open.call_args.args[0]
                self.assertEqual(req.full_url, base + "/v1/models")
                self.assertTrue(req.get_header("X-api-key") == KEY)
                self.assertEqual(req.get_header("Anthropic-version"), "2023-06-01")

    def test_check_failures_and_echoed_key(self):
        # This punctuation-bearing fake is deliberately outside the generic token patterns.
        fake = "unit.test!credential"
        keystore.save(ENV, fake)
        for code in (401, 403, 429):
            body = response({"error": {"message": "denied " + fake}})
            self.open.side_effect = urllib.error.HTTPError("https://unit.test", code, "", {}, body)
            result = self.provider.check_key()
            self.assertFalse(result["ok"])
            self.assertTrue(result["message"].startswith("密钥无效" if code != 429 else self.provider.label))
            self.assertIn("denied", result["message"])
            self.assertTrue(fake not in result["message"])
        self.reply({"data": [{"id": fake}]})
        self.assertTrue(fake not in json.dumps(self.provider.check_key(), ensure_ascii=False))
        self.reply({"choices": [{"message": {"content": "echo " + fake}}]})
        self.assertTrue(fake not in self.provider.complete("hello"))
        for exc in (urllib.error.URLError(fake), TimeoutError(fake)):
            self.open.side_effect = exc
            result = self.provider.check_key()
            self.assertEqual(result, dict(ok=False, message=f"连不上 api.deepseek.com（{type(exc).__name__}）。", models=[]))

    def test_key_routes(self):
        from desk import server

        if find_spec("httpx") is not None:
            from fastapi.testclient import TestClient
            client = TestClient(server.app, base_url="http://localhost",
                                headers={"Authorization": "Bearer " + config.api_token()})
            self.addCleanup(client.close)

            def request(method, pid, data=None):
                suffix = "test" if method == "POST" else "key"
                resp = client.request(method, f"/api/providers/{pid}/{suffix}", json=data)
                return resp.status_code, resp.json()
        else:
            def request(method, pid, data=None):
                try:
                    if method == "PUT":
                        return 200, server.put_provider_key(pid, server.ProviderKey(**data))
                    if method == "DELETE":
                        return 200, server.delete_provider_key(pid)
                    return 200, server.test_provider_key(pid)
                except HTTPException as exc:
                    return exc.status_code, {"detail": exc.detail}

        code, body = request("PUT", "deepseek", {"key": KEY})
        self.assertTrue(KEY not in json.dumps(body))
        self.assertEqual(code, 200)
        self.assertTrue(body["provider"]["key"]["set"])
        self.assertTrue(body["provider"]["available"])
        self.assertEqual(body["shared"], ["deepseek_pro"])
        self.reply({"data": [{"id": "deepseek-v4-pro"}]})
        code, body = request("POST", "deepseek_pro")
        self.assertEqual((code, body["ok"]), (200, True))
        code, body = request("DELETE", "deepseek_pro")
        self.assertEqual(code, 200)
        self.assertFalse(body["provider"]["key"]["set"])
        self.assertFalse(self.provider.available()[0])
        for method in ("PUT", "DELETE", "POST"):
            for pid, expected, detail in [("unknown", 404, "没有这个模型来源"),
                                          ("gpt_sol", 422, "这个来源用研究台专用登录，没有 API 密钥可填：在「模型来源」页点「登录」。")]:
                if (method, pid) == ("POST", "gpt_sol"):
                    continue  # Codex signs in on its own: its test button asks the model instead (below)
                self.assertEqual(request(method, pid, {"key": KEY} if method == "PUT" else None),
                                 (expected, {"detail": detail}))
        passed = {"ok": True, "message": "登录有效，GPT-6.2-Sol 可以使用。", "models": []}
        with patch.object(providers.Provider, "check_login", return_value=passed) as login:  # never a real model call
            self.assertEqual(request("POST", "gpt_sol"), (200, passed))
            login.assert_called_once()
        self.assertEqual(request("PUT", "deepseek", {"key": KEY + " test"}),
                         (422, {"detail": "密钥里有空格、换行或中文字符，请重新复制一次。"}))
