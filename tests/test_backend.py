"""Offline integration tests. All mutable state and every executable fixture are local to a test."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from desk import (agents, commander, config, dashboard, ground, inbox, jobs, ledger, onboarding, org, outputs, performance,
                  pipeline, prices, procs, projects, providers, quota, render, repository, room, sandbox, today)
from desk.privacy import diagnostic, redact
from desk.store import Run, _write_json, now


real_series = prices.series


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        root = config.ROOT
        self.mock(config, "ROOT", self.tmp)
        shutil.copyfile(root / "config.example.toml", self.tmp / "config.example.toml")
        overrides = self.tmp / "local.toml"
        # A new desk has no holders (org.py); these tests run with the ones a desk came with before, preset in config.
        preset = ("[org]\n" + "".join(f"{r} = {json.dumps(h)}\n" for r, h in org._LEGACY.items()) + "[org.backups]\n"
                  + "".join(f"{r} = {json.dumps(b)}\n" for r, b in org._LEGACY_BACKUPS.items()))
        overrides.write_text('[paths]\nruns_dir = ' + json.dumps(str(self.tmp / "runs")) +
                             '\nskill_dir = ' + json.dumps(str(self.tmp / "skills")) +
                             '\n[roles]\ndefault = ["bogus"]\n' + preset, encoding="utf-8")
        self.mock(config, "CONFIG", overrides)
        self.mock(config, "DATA", self.tmp / "data")
        self.mock(config, "TOKEN_FILE", self.tmp / "fixture-token")
        config.settings.cache_clear()
        self.addCleanup(config.settings.cache_clear)
        from desk import server
        self.server = server
        self.mock(providers, "_REGISTRY", {})
        self.mock(providers, "_CACHE", {})
        self.mock(prices, "series", lambda symbols: {s: {} for s in symbols})
        self.mock(sandbox, "check", lambda kind, cfg, binary, refresh=False: (True, "测试沙盒"))  # no Codex in tests
        # The desk's own CLI logins, stubbed as signed in: no test starts claude or codex to ask (agents.py).
        self.mock(agents, "status", lambda kind, binary, refresh=False: dict(agents.signed_out(), signed_in=True))
        self.mock(agents, "_SIGNIN", {})
        self.mock(providers, "_FAILED", {})
        self.mock(providers, "find_agy_bin", lambda cfg_bin="": None)  # never this computer's agy
        self.pool = providers.registry()
        self.calls = []
        for p in self.pool.values():
            p.available = Mock(return_value=(True, "可用"))
            p.complete = Mock(side_effect=lambda prompt, system="", workdir=None, owner=None, write=False, reads=(),
                              effort=None, p=p: self.answer(p, prompt, workdir, owner))
        self.run = Run.create({"symbol": "TEST", "date": date.today().isoformat(), "name": "样例"})
        self.run.set(status="done")
        self.pid = self.run.state()["project"]
        self.addCleanup(self.drain)

    def mock(self, obj, key, value):
        return self.stack.enter_context(patch.object(obj, key, value))

    def drain(self):
        until = time.monotonic() + 8
        while jobs.keys() and time.monotonic() < until:
            time.sleep(.01)
        self.assertEqual(jobs.keys(), [])

    def answer(self, p, prompt, cwd, owner):
        self.calls.append((p.name, prompt, owner))
        if "只计算，不做投资判断" in prompt:
            (cwd / "result.md").write_text("1 + 1 = 2", encoding="utf-8")
            _write_json(cwd / "result.json", {"value": 2})
            (cwd / "calc.py").write_text("print(1 + 1)", encoding="utf-8")
            return "已计算"
        if "一至五个任务" in prompt:
            data = {"tasks": [{"title": "计算净值", "detail": "说明依据", "owner": "equity", "kind": "analysis"}]}
        elif "独立复核以下任务" in prompt:
            data = {"verdict": "有异议", "findings": [{"claim_id": "C-EQ-1", "severity": "重要", "kind": "逻辑", "text": "证据不足"}]}
        elif "请给出依据与结论" in prompt:
            data = {"result_md": "研究结果", "one_liner": "结论", "claims": [{"text": "估计值", "importance": "决定性"}]}
        elif "你是研究部总助理" in prompt:
            data = {"reply_md": "先看今日清单。", "actions": [{"type": "add_today", "label": "加入", "text": "读报告"}]}
        elif "修订版" in prompt:
            data = {"rating": "持有", "one_liner": "修订完成", "claims": [], "executive_summary_md": "摘要",
                    "thesis_md": "论点", "change_conditions_md": "条件",
                    "final_plan": {"entries": [{"label": "第一批", "price": 8}], "stop": {"price": 7}},
                    "cover": {"bullets": [{"k": "估值", "text": "便宜"}], "kpis": [{"label": "现价"}],
                              "plan_cards": [{"label": "第一批"}]},
                    "chain": {k: "一句话" for k in ("data", "specialists", "debate", "research_manager", "trader",
                                                    "risk_debate", "thesis", "portfolio_manager")}}
        else:
            data = {"reply_md": "我的判断[推断]。", "ask": ["bear"], "suggested_tasks": []}
        return json.dumps(data, ensure_ascii=False)

    def test_config_merge_and_ignored_roles(self):
        cfg = config.settings()
        self.assertNotIn("roles", cfg)
        self.assertIn("claude_fable", cfg["providers"])
        self.assertEqual(cfg["paths"]["skill_dir"], str(self.tmp / "skills"))
        self.assertIn("ta_python", cfg["paths"])
        self.assertEqual(config.deep_merge({"a": {"x": 1, "y": [1]}}, {"a": {"y": []}}), {"a": {"x": 1, "y": []}})

    def test_org_precedence_and_same_vendor(self):
        self.assertEqual(org.assignment("equity")[2], "default")
        org.update("equity", "gpt_sol", ["gpt_astra"])
        p = projects.patch(self.pid, {"holders": {"equity": "claude_sonnet"}})
        self.assertEqual(org.assignment("equity", p), ("claude_sonnet", [], "project"))
        self.assertEqual(org.assignment("equity", projects.patch(self.pid, {"holders": {"equity": None}})),
                         ("gpt_sol", ["gpt_astra"], "org"))
        with self.assertRaises(ValueError):
            org.update("equity", "gpt_sol", ["claude_opus"])

    def empty_org(self):
        """config.toml presets no model, as config.example.toml ships: every position starts empty."""
        cfg = config.settings()["org"]
        cfg.clear()
        cfg["backups"] = {}

    def test_new_desk_positions_start_empty(self):
        self.empty_org()
        config.settings()["paths"]["runs_dir"] = str(self.tmp / "no-runs")  # no run yet either
        self.assertEqual(org.adopt_legacy_defaults(), 0)
        self.assertEqual(json.loads((config.DATA / "org.json").read_text(encoding="utf-8")), {"version": org.ORG_VERSION})
        p = org.position("equity")
        self.assertEqual((p["holder"], p["available"], p["status"], p["source"]), ("", False, org.NOT_SET, "none"))
        self.assertIsNone(org.position("engineer")["runner"])
        self.assertEqual(org.assignment("reviewer"), ("", [], "none"))
        blocked = org.preflight(self.run)
        self.assertEqual({b["role"] for b in blocked}, set(org.ROLES))
        self.assertTrue(all(b["provider"] == "" and b["reason"] == org.NOT_SET for b in blocked))
        self.assertEqual(self.server.providers()["roles"]["equity"], [])
        self.assertEqual(self.server.organization()["positions"][0]["holder"], "")
        with patch.object(pipeline.Pipeline, "stage_frame", side_effect=AssertionError("禁止启动阶段")):
            pipeline.Pipeline(self.run).execute()
        self.assertEqual(self.run.state()["status"], "blocked")
        # Choosing a model, then taking it away again (the effort set meanwhile stays with the position).
        org.update("equity", "gpt_sol", ["gpt_astra"])
        org.set_effort("equity", "high")
        self.assertEqual(org.assignment("equity"), ("gpt_sol", ["gpt_astra"], "org"))
        self.assertEqual(org.update("equity", "", [])["holder"], "")
        self.assertEqual(json.loads((config.DATA / "org.json").read_text(encoding="utf-8"))["equity"], {"effort": "high"})
        with self.assertRaises(ValueError):
            org.update("nobody", "", [])
        # A second start does nothing: the desk is marked.
        self.assertEqual(org.adopt_legacy_defaults(), 0)
        self.assertEqual(org.assignment("bull"), ("", [], "none"))

    def test_desk_from_before_keeps_the_models_it_ran_with(self):
        self.empty_org()
        config.settings()["org"]["bear"] = "gpt_sol"  # a preset in config.toml wins over the old defaults
        config.DATA.mkdir(parents=True, exist_ok=True)
        (config.DATA / "org.json").write_text(json.dumps({"director": {"holder": "gpt_astra", "effort": "max"},
                                                          "quant": {"effort": "low"},
                                                          "risk": {"holder": "claude_sonnet", "backups": []}}),
                                              encoding="utf-8")
        written = org.adopt_legacy_defaults()
        saved = json.loads((config.DATA / "org.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], org.ORG_VERSION)
        self.assertEqual(saved["director"], {"holder": "gpt_astra", "effort": "max", "backups": ["claude_api_opus"]})
        self.assertEqual(saved["quant"], {"effort": "low", "holder": "claude_opus", "backups": ["claude_api_opus"]})
        self.assertEqual(saved["risk"], {"holder": "claude_sonnet", "backups": []})
        self.assertEqual(saved["bear"], {"backups": ["claude_api_opus"]})  # no holder saved: the preset holds it
        self.assertEqual(written, len(org._LEGACY) - 3)  # director and risk had theirs; bear has the preset
        self.assertEqual(org.assignment("bear"), ("gpt_sol", [], "default"))  # a Claude backup never serves GPT
        self.assertEqual(org.assignment("engineer"), ("codex_engineer", [], "org"))
        self.assertEqual(org.assignment("reviewer"), ("gpt_astra", ["gpt_sol"], "org"))
        self.assertEqual(org.adopt_legacy_defaults(), 0)

    def test_desk_with_runs_but_no_org_file_keeps_the_old_models(self):
        self.empty_org()  # self.run exists: a desk that ran studies before org.json existed
        self.assertEqual(org.adopt_legacy_defaults(), len(org._LEGACY))
        self.assertEqual(org.assignment("equity"), ("claude_opus", ["claude_api_opus"], "org"))
        self.assertFalse(org.preflight(self.run))

    def test_connect_link_trades_a_one_time_code_for_the_token(self):
        from desk import connect
        self.mock(connect, "_CODES", {})
        self.mock(connect, "_FAILED", [0])
        url = self.server.connect_link()["url"]
        code = url.split("#connect=")[1]
        self.assertEqual(url, f"http://127.0.0.1:{config.settings()['server']['port']}/#connect={code}")
        self.assertEqual(self.server.connect_browser(self.server.ConnectCode(code=code)), {"token": config.api_token()})
        with self.assertRaises(HTTPException) as used:
            self.server.connect_browser(self.server.ConnectCode(code=code))  # once only
        self.assertEqual(used.exception.status_code, 403)
        self.assertNotIn(config.api_token(), str(used.exception.detail))
        old = connect.new_code()
        connect._CODES[old] = time.time() - 1  # past its 10 minutes
        self.assertFalse(connect.redeem(old))
        fresh = connect.new_code()
        for _ in range(connect.MAX_FAILED):
            connect.redeem("guess")
        self.assertFalse(connect.redeem(fresh))  # too many wrong codes drop every open one

    def test_setup_state_for_the_start_page(self):
        self.empty_org()
        self.mock(onboarding, "node_path", lambda: None)  # no Node.js on this computer
        s = self.server.setup_state()
        self.assertFalse(s["ready"])
        self.assertFalse(s["node"]["ok"])
        self.assertEqual(s["positions"]["set"], 0)
        self.assertEqual(len(s["positions"]["unset"]), s["positions"]["total"])
        self.assertEqual([c["kind"] for c in s["clis"]], [k for k in agents.KINDS if any(p.kind == k for p in self.pool.values())])
        org.update("equity", "gpt_sol", [])
        self.assertEqual(self.server.setup_state()["positions"]["set"], 1)
        self.mock(ground, "ta", lambda args, timeout=0: (0, "| metric | value |"))
        self.assertTrue(self.server.setup_check()["ok"])
        self.mock(ground, "ta", lambda args, timeout=0: (1, "Traceback: no network"))
        got = self.server.setup_check()
        self.assertFalse(got["ok"])
        self.assertIn("Node.js", got["detail"])
        self.assertIn("no network", got["detail"])

    def test_preflight_block_then_resume_dispatch(self):
        p = self.pool["claude_sonnet_web"]
        p.available.return_value = False, "请登录"
        with patch.object(pipeline.Pipeline, "stage_frame", side_effect=AssertionError("禁止启动阶段")) as stage:
            pipeline.Pipeline(self.run).execute()
            stage.assert_not_called()
        self.assertEqual(self.run.state()["status"], "blocked")
        self.assertEqual(self.run.events()[-1]["blocked"]["roles"][0]["role"], "web_researcher")
        p.available.return_value = True, "可用"
        self.assertFalse(org.preflight(self.run))
        with patch.object(self.server, "run_pipeline") as runner:
            self.server.resume(self.run.id)
            for _ in range(100):
                if runner.called:
                    break
                time.sleep(.01)
            runner.assert_called_once_with(self.run.id)
        self.assertIsNone(self.run.state()["blocked"])

    def test_gated_pause_releases_the_run_worker(self):
        run = Run.create({"symbol": "TEST", "date": date.today().isoformat()}, "gated")
        with ExitStack() as stack:
            for stage in pipeline.STAGES:
                stack.enter_context(patch.object(pipeline.Pipeline, f"stage_{stage}", return_value=None))
            pipeline.Pipeline(run).execute()  # returns at the gate instead of sleeping in the worker
            self.assertEqual((run.state()["status"], run.state()["waiting_after"]), ("paused", "frame"))
            self.server.recover()  # a restart leaves a paused run waiting, not interrupted
            self.assertEqual(run.state()["status"], "paused")
            runner = stack.enter_context(patch.object(self.server, "run_pipeline", side_effect=pipeline.run_pipeline))
            self.assertEqual(self.server.advance(run.id, self.server.Advance())["continuing_after"], "frame")
            for _ in range(300):
                if run.state().get("waiting_after") == "ground" and not self.server._JOBS.get(run.id):
                    break
                time.sleep(.01)
            runner.assert_called_once_with(run.id)
            st = run.state()
            self.assertEqual((st["status"], st["waiting_after"], st["stages"]["frame"]["status"]), ("paused", "ground", "done"))

    def test_gated_stop_then_resume_waits_at_the_same_gate(self):
        run = Run.create({"symbol": "TEST", "date": date.today().isoformat()}, "gated")
        with ExitStack() as stack:
            stages = {s: stack.enter_context(patch.object(pipeline.Pipeline, f"stage_{s}", return_value=None))
                      for s in pipeline.STAGES}
            pipeline.Pipeline(run).execute()
            self.server.cancel(run.id)  # stopped while waiting at the frame gate
            self.assertEqual(run.state()["status"], "stopped")
            stack.enter_context(patch.object(self.server, "run_pipeline", side_effect=pipeline.run_pipeline))
            self.server.resume(run.id)
            for _ in range(300):
                if run.state()["status"] == "paused" and not self.server._JOBS.get(run.id):
                    break
                time.sleep(.01)
            stages["ground"].assert_not_called()  # resuming did not skip the approval
            self.assertEqual((run.state()["status"], run.state()["waiting_after"]), ("paused", "frame"))
            with self.assertRaises(HTTPException) as refused:  # a page that shows another gate approves nothing
                self.server.advance(run.id, self.server.Advance(stage="ground"))
            self.assertEqual(refused.exception.status_code, 409)
        with self.assertRaises(ValueError):  # spec edits have the same limits as a new run
            self.server.Advance(spec_patch={"debate_rounds": 20})
        sent = self.server.Advance(spec_patch={"peers": ["MSFT"], "bogus": 1}).spec_patch
        self.assertEqual(sent.model_dump(exclude_unset=True), {"peers": ["MSFT"]})

    def test_reverify_needs_a_finished_first_review(self):
        self.run.update(lambda s: s["stages"]["build"].update(status="done"))
        with self.assertRaises(HTTPException) as refused:
            self.server.reverify_(self.run.id)
        self.assertEqual(refused.exception.status_code, 409)
        claim = self.run.add_claims("portfolio_manager", "build", [{"text": "持有"}])[0]
        with patch.object(self.server, "queue_job") as queued:
            first = self.server.object_(self.run.id, self.server.Objection(claim_id=claim["id"], text="证据不足"))
            self.run.update(lambda s: s["stages"]["verify"].update(status="done"))
            second = self.server.object_(self.run.id, self.server.Objection(claim_id=claim["id"], text="还是不足"))
        self.assertEqual((first["reverify_started"], second["reverify_started"]), (False, True))
        self.assertEqual((queued.call_count, queued.call_args.args[0].id, queued.call_args.kwargs), (1, self.run.id, {"verify": True}))

    def test_claim_ids_sources_warnings_and_a_torn_event_log(self):
        run = self.run
        made = run.add_claims("equity", "ideas", [{"text": "一"}, {"text": " "}, {"text": "二"}])
        self.assertEqual([c["id"] for c in made], ["C-EQ-1", "C-EQ-2"])
        run.save_claims([c for c in run.claims() if c["id"] != "C-EQ-1"])
        self.assertEqual(run.add_claims("equity", "ideas", [{"text": "三"}])[0]["id"], "C-EQ-3")  # C-EQ-2 is not reused
        a = run.add_source("同一篇报道", "网络", "2026-12-12", kind="网络", text="营收 10 亿")
        b = run.add_source("同一篇报道", "网络", "2026-12-12", kind="网络", text="利润 2 亿")
        self.assertEqual((a != b, run.add_source("同一篇报道", "网络", "2026-12-12", kind="网络", text="营收 10 亿")), (True, a))
        g = ground.Ground(run)  # Build fetching the peers again for another peer set keeps the first file
        s1 = g.save("peers", "旧同业", "同业指标（2 家）", "fixture")
        s2 = g.save("peers", "新同业", "同业指标（2 家）", "fixture")
        self.assertEqual((s1 != s2, g.save("peers", "新同业", "同业指标（2 家）", "fixture")), (True, s2))
        self.assertEqual((run.source_text(s1), run.source_text(s2)), ("旧同业", "新同业"))
        self.assertEqual(pipeline.Pipeline(run).ids("peers"), [s2])
        run.warn("脚本输出 sk-fixture0123456789abcdef")
        self.assertNotIn("sk-fixture", json.dumps(run.state()["warnings"]))
        with open(run.dir / "events.jsonl", "a", encoding="utf-8") as fh:
            fh.write('{"seq": 9999, "kind": "chat", "te')  # a crash in the middle of a write
        run.event("system", "note", "下一条")
        self.assertEqual([e["text"] for e in run.events()][-1], "下一条")
        self.assertFalse(any(e["seq"] == 9999 for e in run.events()))
        self.server.recover()  # one damaged log does not stop the desk from starting

    def test_revision_rounds_task_claims_and_independence(self):
        run = self.run
        for name in ("reviewer~ruling1", "portfolio_manager~revision2", "equity~resp1"):
            run.save_role_output(name, {})
        self.assertEqual(pipeline.next_round(run), 3)
        run.save_role_output("equity", {"report_md": "正文"})
        run.add_claims("equity", "ideas", [{"text": "流水线结论"}])
        run.add_claims("equity", "ideas", [{"text": "未复核的聊天任务结论"}], task="T-009")
        block = pipeline.outputs_block(run, ["equity"])
        self.assertEqual(("流水线结论" in block, "未复核的聊天任务结论" in block), (True, False))
        for role_id, vendor in (("equity", "claude"), ("reviewer", "gpt"), ("challenger", "gpt")):
            ledger.new_task(run, role_id, role_id, status="done", vendor=vendor)
        p = pipeline.Pipeline(run)
        p._independence()
        self.assertTrue(run.state()["independent_review"])
        ledger.new_task(run, "portfolio_manager~revision3", "修订", status="done", vendor="gpt")
        p._independence()  # the decision revised during Verify by the reviewer's vendor
        self.assertFalse(run.state()["independent_review"])

    def test_numbers_after_chinese_text_are_counted(self):
        from desk import evidence
        self.assertEqual(evidence.numbers_in("净利润增长12.5%，ROE为16.2%，见 S12 与 Q3"), (12.5, 16.2))
        cov = evidence.marker_coverage("净利润增长12.5%[S1]。营收增长8%。")
        self.assertEqual((cov["numbers"], cov["marked"]), (2, 1))

    def test_codex_writes_only_for_compute_and_children_get_no_other_keys(self):
        import tomllib
        p = self.pool["codex_engineer"]
        seen = []
        def fake(cmd, **kwargs):
            seen.append((cmd, kwargs.get("env") or {}))
            return Mock(returncode=1, stdout="", stderr="fixture")
        def table(cmd, name):
            arg = next(a for a in cmd if a.startswith(f"permissions.{name}="))
            return tomllib.loads("t = " + arg.split("=", 1)[1])["t"]
        work = self.tmp / "work" / "T1"
        work.mkdir(parents=True)
        config.DATA.mkdir(exist_ok=True)
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture-ds", "CLAUDE_CODE_OAUTH_TOKEN": "fixture-cc",
                                     "FIXTURE_PLAIN": "1", "FIXTURE_SERVICE_TOKEN": "fixture-tok"}), \
                patch.object(procs, "run", side_effect=fake):
            for write in (False, True):
                with self.assertRaises(providers.ProviderError):
                    p._cli("codex-fixture", "x", "", work, None, write=write, reads=(self.tmp / "work",))
            plain = procs.child_env()
            kept = procs.child_env(keep=["fixture_service_token"])
        reader, engineer = (cmd for cmd, _ in seen)
        env = seen[0][1]  # the reader call's environment, made while the fixture keys were set
        for cmd in (reader, engineer):  # never the user's config, rules or a legacy sandbox flag
            self.assertEqual(("--ignore-user-config" in cmd, "--ignore-rules" in cmd, "-s" in cmd), (True, True, False))
            self.assertIn('approval_policy="never"', cmd)
        r, e = table(reader, "research_desk_reader"), table(engineer, "research_desk_engineer")
        data, wd = str(config.DATA.resolve()), str(work.resolve())
        self.assertEqual((r["network"]["enabled"], r["filesystem"].get(wd), r["filesystem"].get(data)), (False, "read", "deny"))
        self.assertEqual((e["filesystem"][wd], e["filesystem"][data], e["filesystem"][":minimal"]), ("write", "deny", "read"))
        self.assertNotIn("write", [v for k, v in e["filesystem"].items() if k != wd])
        self.assertTrue(e["network"]["enabled"])
        self.assertIn("query2.finance.yahoo.com", e["network"]["domains"])
        self.assertIn("network_proxy", engineer)
        self.assertNotIn("network_proxy", reader)
        self.assertFalse((work / ".tmp").exists())  # the engineer's temp folder goes with the call
        # No MXC on this machine: reads fall back to plain read-only, compute does not run at all.
        seen.clear()
        with patch.object(sandbox, "check", return_value=(False, "沙盒检查未通过：能读到研究台的数据目录")), \
                patch.object(procs, "run", side_effect=fake):
            with self.assertRaises(providers.ProviderError):
                p._cli("codex-fixture", "x", "", work, None)
            with self.assertRaisesRegex(providers.ProviderError, "执行端沙盒不可用"):
                p._cli("codex-fixture", "x", "", work, None, write=True)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0][seen[0][0].index("-s") + 1], "read-only")
        self.assertIn("--ignore-user-config", seen[0][0])
        self.assertEqual(("DEEPSEEK_API_KEY" in env, "CLAUDE_CODE_OAUTH_TOKEN" in env, env.get("FIXTURE_PLAIN")),
                         (False, False, "1"))
        # Codex runs against the desk's own login folder, and is told how that login is stored.
        self.assertEqual(env["CODEX_HOME"], str(config.DATA.resolve() / "agents" / "codex"))
        self.assertIn('cli_auth_credentials_store="auto"', reader)
        self.assertEqual(("DEEPSEEK_API_KEY" in plain, "CLAUDE_CODE_OAUTH_TOKEN" in plain), (False, False))
        # anything named like a credential stays back too, unless the caller keeps it by name
        self.assertEqual(("FIXTURE_SERVICE_TOKEN" in env, "FIXTURE_SERVICE_TOKEN" in plain, kept.get("FIXTURE_SERVICE_TOKEN")),
                         (False, False, "fixture-tok"))

    def test_failed_price_refresh_waits_before_retrying(self):
        with patch.object(prices, "_fetch", return_value=None) as fetch, patch.object(prices, "_PENDING", {}), \
                patch.object(prices, "_FAILED", {}):
            real_series(["TEST"])
            prices._PENDING["TEST"].result(timeout=2)
            real_series(["TEST"])  # offline: no second fetch on the next poll
            fetch.assert_called_once_with("TEST")

    def test_commander_gate_card_names_its_gate(self):
        run = Run.create({"symbol": "TEST", "date": date.today().isoformat()}, "gated")
        self.assertIsNone(commander._waiting(run.id))
        run.set(status="paused", waiting_after="frame")
        self.assertEqual((commander._waiting(run.id), commander._waiting("../" + run.id)), ("frame", None))

    def test_failed_review_can_be_retried_and_restart_clears_revisions(self):
        run = self.run
        task = ledger.new_task(run, "equity", "分析", kind="analysis", status="done", origin="chat")
        review = ledger.new_task(run, "reviewer", "审阅", kind="review", parent=task["id"], reviews=task["id"], status="working")
        ledger.update_task(run, task["id"], review=dict(status="pending", task=review["id"], findings=[]))
        room._fail(run, review, "复核员不可用")
        self.assertEqual(room.get_task(run, task["id"])["review"]["status"], "failed")  # no longer waits forever
        self.server.review_task_again(run.id, task["id"])
        self.drain()
        self.assertEqual(room.get_task(run, task["id"])["review"]["status"], "objected")
        with self.assertRaises(HTTPException) as refused:  # only a failed or stopped review is run again
            self.server.review_task_again(run.id, task["id"])
        self.assertEqual(refused.exception.status_code, 409)
        revision = ledger.new_task(run, "portfolio_manager~revision1", "修订", status="working")
        room.recover(run)  # the run is done, so its decision revision cannot still be running after a restart
        self.assertEqual(room.get_task(run, revision["id"])["status"], "stopped")

    def test_run_id_must_match_exactly(self):
        with self.assertRaises(HTTPException) as refused:  # Windows would open the same folder under a second lock
            self.server.get_run(self.run.id.lower())
        self.assertEqual((refused.exception.status_code, self.server.get_run(self.run.id).id), (404, self.run.id))

    def test_report_escapes_model_written_fields(self):
        from desk.report import build
        run = self.run
        run.add_source("网页", "网络", "<img src=x onerror=alert(1)>", kind="网络", text="正文")
        claim = run.add_claims("portfolio_manager", "build", [{"text": "持有", "tag": "<b>数据</b>", "importance": "决定性"}])[0]
        run.add_objection(claim["id"], "复核员", "证据不足", "致命")
        claims = run.claims()
        claims[0]["objections"][0].update(ruling="<i>成立</i>", status="ruled")
        run.save_claims(claims)
        page = build.Report(run, True)
        text = page.appendix() + page.verification()
        self.assertEqual(["<img src=x" in text, "<b>数据</b>" in text, "<i>成立</i>" in text], [False, False, False])
        self.assertIn("&lt;img src=x", text)

    def test_bad_json_tries_the_backup_before_failing(self):
        org.update("equity", "claude_opus", ["claude_sonnet"])
        self.pool["claude_opus"].complete.side_effect = lambda prompt, **kw: "不是 JSON"
        self.pool["claude_sonnet"].complete.side_effect = lambda prompt, **kw: json.dumps({"responses": []})
        out = pipeline.Pipeline(self.run).call("equity~resp7", "response", "回应异议", "资料")
        self.assertEqual((out["responses"], out["_meta"]["provider"]), ([], "claude_sonnet"))
        self.assertEqual(self.pool["claude_opus"].complete.call_count, 2)  # asked once more for JSON, then the backup
        self.pool["claude_sonnet"].complete.side_effect = lambda prompt, **kw: "也不是"
        with self.assertRaises(ValueError):
            pipeline.Pipeline(self.run).call("equity~resp8", "response", "回应异议", "资料")

    def test_report_holds_as_draft_until_blocking_objections_are_ruled(self):
        from desk.report import build
        run = self.run
        claim = run.add_claims("portfolio_manager", "build", [{"text": "评级增持", "tag": "推断", "importance": "决定性"}])[0]
        run.add_objection(claim["id"], "挑战者", "估值偏高", "重要", "逻辑")  # 重要 on a 决定性 claim: blocking
        run.add_objection(claim["id"], "复核员", "措辞", "次要", "口径")  # advisory: never holds the report
        fid = run.claims()[0]["objections"][0]["fid"]
        with patch.object(pipeline.render, "build") as render_build:
            self.assertEqual(pipeline.publish(run, run.id), [fid])
            render_build.assert_called_once_with(run, run.id, final=False)
        self.assertEqual(run.state()["report_hold"]["blocking"], [fid])
        page = build.Report(run, False)
        self.assertIn("1 条阻断异议未裁决", page.cover())
        oid = run.claims()[0]["objections"][0]["id"]
        self.assertIn(f"以下阻断异议还没有裁决，裁决之前本报告不能定稿：{oid}（{fid}）", page.verification())
        hold = [x for x in inbox.snapshot()["items"] if x["kind"] == "hold"]
        self.assertEqual([a["url"] for a in hold[0]["actions"]], [f"#/r/{run.id}/claims", f"/api/runs/{run.id}/reverify"])
        with self.assertRaises(jobs.Conflict):
            room.finalize(run)  # still unruled
        with self.assertRaises(KeyError):
            room.rule(run, "F-none", "驳回")
        self.assertEqual(room.rule(run, fid, "驳回", "证据充分")["blocking_left"], [])
        with self.assertRaises(jobs.Conflict):
            room.rule(run, fid, "成立")  # one ruling per objection
        self.assertEqual(run.claims()[0]["objections"][0]["ruling_note"], "投委会主席：证据充分")
        with patch.object(pipeline.render, "build") as render_build:
            room.finalize(run)
            self.drain()
            render_build.assert_called_once()
            self.assertTrue(render_build.call_args.kwargs["final"])
        self.assertIsNone(run.state()["report_hold"])
        self.assertEqual(run.events()[-1]["text"], "阻断异议都已裁决，报告已定稿")
        with self.assertRaises(jobs.Conflict):
            room.finalize(run)  # nothing held any more

    def test_output_checks_normalise_drop_and_cover_objections(self):
        pm = {"rating": "增持（Overweight）", "executive_summary_md": "摘要", "thesis_md": "论点", "change_conditions_md": "条件",
              "final_plan": {"entries": [{"label": "第一批", "price": "41.40"}], "stop": {"price": 37.7}},
              "cover": {"bullets": [{"k": "估值", "text": ""}], "kpis": [], "plan_cards": []}, "chain": {},
              "claims": [{"text": "便宜", "tag": "数据/推断", "importance": "高"}, {"text": ""}, "坏的"]}
        res = outputs.check("portfolio_manager", pm)
        self.assertEqual((res.fatal, res.retry), ([], []))
        self.assertEqual((pm["rating"], pm["final_plan"]["entries"][0]["price"], pm["cover"]["bullets"]), ("增持", 41.4, []))
        self.assertEqual([(c["text"], c["tag"], c["importance"]) for c in pm["claims"]], [("便宜", "推断", "一般")])
        bad = {"rating": "强烈推荐", "thesis_md": "论点", "final_plan": {"entries": "第一批 41", "stop": {"price": "约 37"}}}
        res = outputs.check("portfolio_manager", bad)
        self.assertTrue(any("rating" in x for x in res.fatal) and any("executive_summary_md" in x for x in res.fatal))
        self.assertTrue(any("cover" in x for x in res.retry) and any("stop.price" in x for x in res.retry))
        reviewer = {"summary_md": "复核", "objections": [{"claim_id": "C-1", "text": "数字错"}, {"claim_id": "C-2"}]}
        self.assertEqual(len(outputs.check("reviewer", dict(reviewer)).retry), 3)  # severity, text, verdicts list
        final = outputs.check("reviewer", reviewer, final=True)
        self.assertEqual((final.fatal, final.retry), ([], []))
        self.assertEqual(reviewer["objections"], [{"claim_id": "C-1", "text": "数字错", "severity": "重要"}])
        ruling = {"rulings": [{"objection_id": "A", "ruling": "不成立"}], "decision_impact": "无需修订"}
        res = outputs.check("ruling", ruling, expect=["A", "B"])
        self.assertEqual((ruling["rulings"][0]["ruling"], ruling["decision_impact"]), ("驳回", "无"))
        self.assertEqual(res.retry, ["漏掉了这些异议：B"])
        self.assertEqual(outputs.parse("task", "不是 JSON")[1].fatal, ["输出不是合法的 JSON 对象"])

    def test_output_check_asks_once_then_uses_the_backup(self):
        org.update("research_manager", "claude_opus", ["claude_sonnet"])
        good = {"rating": "增持", "rationale_md": "理由", "strategy_md": "策略", "claims": [], "one_liner": "增持"}
        answers = iter([json.dumps({"rating": "强烈推荐", "rationale_md": "理由", "strategy_md": "策略"}),
                        json.dumps(dict(good, rationale_md=""))])  # the repair loses the text: still unusable
        self.pool["claude_opus"].complete.side_effect = lambda prompt, **kw: next(answers)
        self.pool["claude_sonnet"].complete.side_effect = lambda prompt, **kw: json.dumps(dict(good, rating="增持（Overweight）"))
        out = pipeline.Pipeline(self.run).call("research_manager", "research_manager", "裁决", "资料")
        self.assertEqual((out["rating"], out["_meta"]["provider"]), ("增持", "claude_sonnet"))
        self.assertEqual(self.pool["claude_opus"].complete.call_count, 2)
        self.assertIn("rating 应为", self.pool["claude_opus"].complete.call_args.args[0])  # the repair names the problem
        self.assertTrue(out["_meta"]["format_fixes"])
        # A ruling that skips an objection is asked once more, then accepted with the gap recorded.
        org.update("reviewer", "gpt_astra", ["gpt_sol"])
        rulings = iter([json.dumps({"rulings": [{"objection_id": "A", "ruling": "驳回"}], "decision_impact": "无"}),
                        json.dumps({"rulings": [{"objection_id": "A", "ruling": "驳回"}], "decision_impact": "无需修订"})])
        self.pool["gpt_astra"].complete.side_effect = lambda prompt, **kw: next(rulings)
        out = pipeline.Pipeline(self.run).call("reviewer~ruling9", "ruling", "裁决", "资料", expect=["A", "B"])
        self.assertEqual((out["decision_impact"], self.pool["gpt_astra"].complete.call_count), ("无", 2))
        self.assertIn("漏掉了这些异议：B", out["_meta"]["format_fixes"])

    def test_sandbox_probe_python_roots_and_bad_settings(self):
        venv, base, src, extra = (self.tmp / x for x in ("venv", "base", "src/pkg", "extra"))
        site = venv / "Lib" / "site-packages"
        for d in (site, base, src, extra, venv / "Scripts"):
            d.mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text(f"home = {base}\nversion = 3.11.9\n", encoding="utf-8")
        (site / "extra.pth").write_text(f"{extra}\nimport os\n", encoding="utf-8")
        (site / "__editable___pkg_1_0_finder.py").write_text(f"MAPPING: dict = {{'pkg': {str(src)!r}}}\n", encoding="utf-8")
        exe = venv / "Scripts" / "python.exe"
        exe.write_text("", encoding="utf-8")
        norm = lambda paths: {os.path.normcase(str(Path(p).resolve())) for p in paths}
        self.assertEqual(norm(sandbox.python_roots(exe)), norm([venv, base, src, extra]))
        line = lambda **kw: Mock(returncode=0, stderr=b"", stdout=("RDCHECK " + json.dumps(kw)).encode())
        good = dict(canary="denied", outside="denied", inside="written", link="denied", direct="blocked", proxy=True)
        with patch.object(procs, "run", return_value=line(**good)) as run:
            ok, why = sandbox._probe("engineer", {"network": True}, "codex-fixture")
        self.assertTrue(ok)
        self.assertIn(f"{len(sandbox.DATA_DOMAINS)} 个数据域名", why)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--permission-profile") + 1], "research_desk_engineer")
        self.assertEqual(run.call_args.kwargs["env"]["CODEX_HOME"], str(config.DATA.resolve() / "agents" / "codex"))
        self.assertIn('shell_environment_policy.inherit="core"', cmd)  # the same command the desk's runner uses
        with patch.object(procs, "run", return_value=line(**dict(good, link="linked"))):
            self.assertEqual(sandbox._probe("engineer", {"network": True}, "codex-fixture")[1],
                             "沙盒检查未通过：能在任务目录里建指向数据目录的链接")
        with patch.object(procs, "run", return_value=line(**dict(good, canary="read", direct="connected"))):
            self.assertEqual(sandbox._probe("engineer", {"network": True}, "codex-fixture"),
                             (False, "沙盒检查未通过：能读到研究台的数据目录；能绕过代理直连外网"))
        with patch.object(procs, "run", return_value=Mock(returncode=1, stdout=b"", stderr=b"MXC unavailable")):
            self.assertEqual(sandbox._probe("reader", {}, "codex-fixture"), (False, "Codex 沙盒没有运行检查脚本：MXC unavailable"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.domains({"allowed_domains": ["evil.example/x"]})
        with self.assertRaises(sandbox.SandboxError):
            sandbox._s(self.tmp / "R&D")

    def test_any_model_can_hold_the_engineer_post_and_its_code_runs_in_the_sandbox(self):
        from desk import engineer
        self.mock(engineer, "sandbox_binary", lambda: "codex-fixture")
        self.assertEqual(org.position("engineer")["runner"]["mode"], "codex")
        org.update("engineer", "claude_opus", [])
        org.set_effort("engineer", "xhigh")
        self.assertEqual(org.position("engineer")["runner"]["mode"], "desk")
        replies = iter([
            "先看数据。\n### ../evil.py\n```python\nprint(1)\n```\nRUN ../evil.py",  # refused: nothing runs
            "### calc.py\n```python\nraise SystemExit(1)\n```\nRUN calc.py",  # runs and fails
            "### calc.py\n````python\ns = '```'\nprint(s)\n````\n### notes.txt\n```\nok\n```\nRUN calc.py",
            json.dumps({"result_md": "均值 2", "one_liner": "算完了", "claims": []}),  # the owner (equity) writes it up
        ])
        prompts = []

        def write_code(prompt, **kw):
            prompts.append(prompt)
            return next(replies)
        self.pool["claude_opus"].complete.side_effect = write_code
        runs = []

        def sandboxed(cmd, **kw):
            runs.append((cmd, kw))
            if len(runs) == 1:
                return Mock(returncode=1, stdout=b"", stderr=b"Traceback: SystemExit 1")
            (Path(kw["cwd"]) / "result.json").write_text('{"value": 2}', encoding="utf-8")
            (Path(kw["cwd"]) / "result.md").write_text("1 + 1 = 2", encoding="utf-8")
            return Mock(returncode=0, stdout=b"done", stderr=b"")
        with patch.dict(os.environ, {"FIXTURE_SERVICE_TOKEN": "fixture-tok"}), patch.object(procs, "run", side_effect=sandboxed):
            task = self.server.create_task(self.run.id, self.server.TaskCreate(title="重算", owner="equity", kind="compute",
                                                                               approve=True))
            self.drain()
        folder = self.run.dir / "work" / task["id"]
        self.assertEqual(len(runs), 2)
        cmd, kw = runs[0]
        self.assertEqual((cmd[cmd.index("--permission-profile") + 1], cmd[cmd.index("--") + 1:]),
                         ("research_desk_engineer", [str(config.path("ta_python")), "-X", "utf8", "-B", "-I", "calc.py"]))
        self.assertIn('shell_environment_policy.inherit="core"', cmd)
        self.assertNotIn("FIXTURE_SERVICE_TOKEN", kw["env"])
        self.assertIn("文件名只能用", prompts[1])  # the refused reply is explained, not run
        self.assertIn("Traceback: SystemExit 1", prompts[2])  # the failed run's output goes back to the model
        self.assertIn("raise SystemExit(1)", prompts[2])  # with the code as it stands
        self.assertEqual((folder / "calc.py").read_text(encoding="utf-8"), "s = '```'\nprint(s)\n")
        self.assertTrue((folder / "notes.txt").is_file() and (folder / "run_log.md").is_file())
        self.assertFalse((folder.parent / "evil.py").exists() or (folder / ".tmp").exists())
        source = self.run.sources()[0]
        self.assertEqual((source["kind"], source["file"]), ("计算", f"work/{task['id']}/result.md"))
        self.assertIn("执行端 · " + self.pool["claude_opus"].label, json.dumps(source, ensure_ascii=False))
        self.assertNotIn("codex_engineer", [a[0] for a in self.calls])
        # the code is written at the engineer post's level, the write-up at the owner's
        self.assertEqual([c.kwargs["effort"] for c in self.pool["claude_opus"].complete.call_args_list],
                         ["xhigh"] * 3 + ["high"])
        self.assertEqual(room.get_task(self.run, task["id"])["status"], "done")

    def test_desk_runner_stops_after_its_rounds_and_never_runs_without_the_sandbox(self):
        from desk import engineer
        p = self.pool["claude_opus"]
        wd = self.tmp / "work" / "T9"
        wd.mkdir(parents=True)
        p.complete.side_effect = lambda prompt, **kw: "### calc.py\n```python\nprint(1)\n```\nRUN calc.py"
        self.mock(engineer, "sandbox_binary", lambda: "codex-fixture")
        with patch.object(procs, "run", return_value=Mock(returncode=0, stdout=b"1", stderr=b"")) as run:
            with self.assertRaisesRegex(providers.ProviderError, f"{engineer.ROUNDS} 轮内没有算出结果.*没有写出 result.json"):
                engineer.run(p, "任务", wd)
            self.assertEqual(run.call_count, engineer.ROUNDS)
        p.complete.reset_mock()
        with patch.object(sandbox, "check", return_value=(False, "沙盒检查未通过：能读到研究台的数据目录")), \
                patch.object(procs, "run") as run:
            with self.assertRaisesRegex(providers.ProviderError, "执行端沙盒不可用.*能读到研究台的数据目录"):
                engineer.run(p, "任务", wd)
            run.assert_not_called()
            p.complete.assert_not_called()  # fails closed before the model writes anything
        self.mock(engineer, "sandbox_binary", lambda: None)
        with self.assertRaisesRegex(providers.ProviderError, "没有找到 Codex CLI"):
            engineer.run(p, "任务", wd)

    def test_desk_runner_file_rules(self):
        from desk import engineer
        wd = self.tmp / "w"
        wd.mkdir()
        files, script, problems = engineer.parse("### calc.py\n```python\nx = 1\n```\n### con.py\n```\n\n```\n"
                                                 "### result.md\n```\nfake\n```\n### a/b.py\n```\n1\n```\nRUN calc.py")
        self.assertEqual(([n for n, _ in files], script, len(problems)), (["calc.py"], "calc.py", 3))
        self.assertEqual(engineer.parse("### calc.py\n````python\nprint('```')\n````\nRUN: `calc.py`"),
                         ([("calc.py", "print('```')\n")], "calc.py", []))
        self.assertEqual(engineer.parse("### calc.py\n```python\n1\n```")[2], ["最后缺少 RUN 行：没有说要运行哪个脚本"])
        outside = self.tmp / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        os.link(outside, wd / "calc.py")  # a second name, inside the folder, for a file outside it
        self.assertFalse(engineer.is_plain(wd, "calc.py"))
        with self.assertRaises(ValueError):
            engineer.read_plain(wd, "calc.py")
        engineer.write_plain(wd, "calc.py", "x = 2\n")  # replaces the link; never writes through it
        self.assertEqual((outside.read_text(encoding="utf-8"), (wd / "calc.py").read_text(encoding="utf-8")),
                         ("secret", "x = 2\n"))
        self.assertTrue(engineer.is_plain(wd, "calc.py"))
        (wd / "sub.py").mkdir()
        with self.assertRaises(ValueError):
            engineer.write_plain(wd, "sub.py", "x")
        with self.assertRaises(FileNotFoundError):
            engineer.read_plain(wd, "result.md")
        ground = self.tmp / "ground"
        ground.mkdir()
        _write_json(ground / "prices.json", {"close": [1, 2], "date": ["a", "b"]})
        (ground / "market.md").write_text("\n# 行情摘要\n| 日期 | 收盘 |", encoding="utf-8")
        listed = engineer.manifest(wd, [ground])
        self.assertIn("- ../ground/prices.json（", listed)  # the path as the script sees it from its folder
        self.assertIn("JSON 对象，键：close、date", listed)
        self.assertIn("../ground/market.md（", listed)
        self.assertIn("开头：# 行情摘要", listed)
        self.assertEqual(engineer.manifest(wd, [self.tmp / "nothing"]), "（没有现成的数据文件）")

    def test_project_counters_defaults(self):
        self.assertEqual(projects.assign({"symbol": "test"})["id"], self.pid)
        projects.patch(self.pid, {"defaults": {"risk_rounds": 3, "peers": ["AAA"]}})
        run = Run.create({"symbol": "TEST", "peers": []})
        self.assertEqual((run.state()["spec"]["risk_rounds"], run.state()["spec"]["peers"]), (3, []))
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(lambda _: projects.next_id(self.pid, "T"), range(18)))
        self.assertEqual(set(ids), {f"T-{i:03d}" for i in range(1, 19)})

    def test_migration_rebuild_and_clone(self):
        run = self.run
        run.roster("equity", role="equity", family="openai", model="样例模型", status="done")
        run.save_role_output("equity", {"report_md": "旧文", "one_liner": "旧结论"})
        claim = run.add_claims("equity", "ideas", [{"text": "旧结论", "importance": "决定性"}])[0]
        obj = run.add_objection(claim["id"], "挑战者", "遗漏", "重要")
        claims = run.claims()
        o = claims[0]["objections"][0]
        del o["fid"], o["level"]
        o.update(ruling="成立")
        run.save_claims(claims)
        run.update(lambda s: s["stages"]["verify"].update(status="done"))
        run.update(lambda s: s.pop("project"))
        (run.dir / "ledger.json").unlink()
        original_events = (run.dir / "events.jsonl").read_bytes()
        self.assertEqual(projects.migrate(), 1)
        task = ledger.read(run)["tasks"][0]
        self.assertEqual((task["model"], task["review"]["status"]), ("样例模型", "objected"))
        before = {p: p.read_bytes() for p in run.dir.rglob("*") if p.is_file()}
        self.assertEqual(projects.migrate(), 0)
        self.assertEqual((run.dir / "events.jsonl").read_bytes(), original_events)
        target = projects.create("沙盒", "TEST", "沙盒")
        for prefix in ("T", "F"):
            for _ in range(5):
                projects.next_id(target["id"], prefix)
        copy = projects.clone(run, target["id"])
        self.assertEqual(ledger.read(copy)["tasks"][0]["id"], "T-006")
        f = ledger.findings(copy)["findings"][0]
        self.assertEqual((f["fid"], f["id"], f["level"]), ("F-006", obj["id"], "blocking"))
        self.assertEqual(ledger.read(copy)["tasks"][0]["review"]["findings"], ["F-006"])
        self.assertTrue(copy.state()["sample"])
        self.assertTrue(all(p.read_bytes() == raw for p, raw in before.items()))

    def test_safe_calc_keeps_argument_commas(self):
        from desk.evidence import calc_matches, safe_calc
        self.assertAlmostEqual(safe_calc("round(34.95*0.25 + 52.74*0.50 + 61.86*0.25, 2)"), 50.57)
        self.assertAlmostEqual(safe_calc("round((50.57 / 42.51 - 1) * 100, 2)"), 18.96)
        self.assertAlmostEqual(safe_calc("max(1, 2) + min(3,4)"), 5)
        self.assertAlmostEqual(safe_calc("1,234.5 + 12,345,678 × 2"), 1234.5 + 24691356)
        self.assertAlmostEqual(safe_calc("58.09 − 44.61"), 13.48)
        self.assertAlmostEqual(safe_calc("5% × 200"), 10)
        self.assertTrue(calc_matches("50.57", safe_calc("round(50.5725, 2)")))

    def test_migration_orders_v1_revision_after_ruling(self):
        run = self.run
        run.roster("portfolio_manager", role="portfolio_manager", family="anthropic", model="甲", status="done")
        run.roster("reviewer~ruling1", role="reviewer", family="openai", model="乙", status="done")
        run.save_role_output("portfolio_manager_v1", {"one_liner": "减持", "rating": "减持"})
        run.save_role_output("reviewer~ruling1", {"one_liner": "维持现仓"})
        run.save_role_output("portfolio_manager", {"one_liner": "持有", "rating": "持有"})
        for who, kind, text in [("portfolio_manager", "working", ""), ("portfolio_manager", "post", "减持"),
                                ("reviewer~ruling1", "post", "维持现仓"), ("portfolio_manager", "working", ""),
                                ("portfolio_manager", "post", "持有")]:
            run.event(who, kind, text)
        run.update(lambda s: s.pop("project"))
        (run.dir / "ledger.json").unlink()
        projects.migrate()
        book = ledger.read(run)
        self.assertEqual([(d["id"], d["kind"], d["text"]) for d in book["decisions"]],
                         [("D-001", "final", "减持"), ("D-002", "ruling", "维持现仓"), ("D-003", "revision", "持有")])
        pm = [(t["title"], t["stage"]) for t in book["tasks"] if t["owner"] == "portfolio_manager"]
        self.assertEqual(pm, [("减持", "build"), ("持有", "verify")])

    def test_finding_levels_and_revision_stage(self):
        for sev, importance, expected in [("重要", "决定性", "blocking"), ("重要", "重要", "advisory"),
                                          ("次要", "决定性", "advisory"), ("致命", "一般", "blocking")]:
            self.assertEqual(ledger.level(sev, importance), expected)
        claim = self.run.add_claims("equity", "ideas", [{"text": "测试"}])[0]
        self.run.add_objection(claim["id"], "用户", "疑问", level="blocking")
        self.assertEqual(ledger.findings(self.run)["open"]["blocking"], 1)
        self.assertEqual(ledger.new_task(self.run, "portfolio_manager~revision2", "修订")["stage"], "verify")

    def test_stop_sleeping_child_and_new_side_job(self):
        run = self.run
        key = run.id + "/chat-fixture"
        def sleep(owner):
            procs.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=35, owner=owner)
        failed = Mock()
        future = jobs.submit(key, sleep, failed)
        for _ in range(200):
            if key in procs.owners():
                break
            time.sleep(.01)
        self.assertIn(key, procs.owners())
        with procs._LOCK:
            child = next(iter(procs._CHILDREN[key]))
        self.server.cancel(run.id)
        future.result(timeout=5)
        self.assertIsNotNone(child.poll())
        failed.assert_called_once_with("已被你停止")
        self.assertEqual(run.state()["status"], "done")
        self.assertEqual(run.events()[-1]["text"], "已停止进行中的对话和任务")
        self.assertNotIn(run.id, procs._STOPPED)
        result = room.chat(run, "继续", "all", ["equity"], "brief")
        self.drain()
        self.assertEqual(run.events(result["seq"])[-1]["kind"], "chat")

    def test_redaction_and_provider_diagnostics(self):
        fake = "a" * 34
        token = "ghp_" + "Ab3" * 12
        for secret in ("sk-demo", "rd_demo", "Bearer short", "x-api-key: short", fake, token):
            self.assertNotIn(secret, redact("before " + secret + " after"))
        slug = "https://example.com/china-merchants-bank-quarterly-profit-rises-2026-10-29.html"
        self.assertEqual(redact(slug), slug)
        self.assertEqual(redact("ResearchDeskQuarterly"), "ResearchDeskQuarterly")
        for text in ("risk-free rate", "| Risk-free | 4.883% |", '"metric": "forward_eps"', "standard_deviation", "bid/ask-spread",
                     "https://abc.xyz/investor/events/event-details/2026/Alphabet-Q3-2026-Earnings-Conference-Call/"):
            self.assertEqual(redact(text), text)  # these used to lose their tail to the key patterns
        self.assertEqual(diagnostic("line1\nline2", 20), "line1 line2")
        event = self.run.event("system", "note", "sk-fixture", body={"values": ["Bearer short"]})
        self.assertNotIn("short", json.dumps(event))
        self.assertNotIn("sk-fixture", self.run.events()[-1]["text"])
        p = providers.Provider("p", {"kind": "codex", "model": "gpt-test"})
        with patch.object(p, "binary", return_value="fake"), patch.object(procs, "run", return_value=Mock(
                returncode=1, stderr=b"sk-fixture\nlogin required")):
            with self.assertRaisesRegex(providers.ProviderError, "login required") as err:
                p.complete("test")
        self.assertNotIn("sk-fixture", str(err.exception))
        self.assertNotIn("\n", str(err.exception))

    def test_replace_file_waits_out_a_brief_lock(self):
        from desk.store import replace_file
        src, dst = self.tmp / "new.json", self.tmp / "state.json"
        src.write_text("1", encoding="utf-8")
        real, denied = os.replace, PermissionError(5, "拒绝访问")
        fails = iter([denied, denied])  # a poll had the target open for a moment

        def flaky(a, b):
            if (err := next(fails, None)) is not None:
                raise err
            real(a, b)
        with patch.object(os, "replace", side_effect=flaky):
            replace_file(src, dst)
        self.assertEqual(dst.read_text(encoding="utf-8"), "1")
        src.write_text("2", encoding="utf-8")
        with patch.object(os, "replace", side_effect=denied), patch.object(time, "sleep"), self.assertRaises(PermissionError):
            replace_file(src, dst)
        self.assertEqual(dst.read_text(encoding="utf-8"), "1")

    def test_openai_compat_request_and_error(self):
        p = providers.Provider("test", {"kind": "openai_compat", "model": "test", "base_url": "https://invalid.test/v1",
                                        "api_key_env": "RD_UNIT_TEST_KEY"})
        with patch.dict(os.environ, RD_UNIT_TEST_KEY="fixture-value"):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')) as call:
                self.assertEqual(p.complete("hello", "rules"), "ok")
                req = call.call_args.args[0]
                self.assertEqual(req.full_url, "https://invalid.test/v1/chat/completions")
                self.assertEqual(json.loads(req.data)["messages"][0], {"role": "system", "content": "rules"})
            err = urllib.error.HTTPError("https://invalid.test", 403, "", {}, io.BytesIO(b'{"error":{"message":"rd_demo denied"}}'))
            with patch("urllib.request.urlopen", side_effect=err), self.assertRaisesRegex(providers.ProviderError, "denied") as got:
                p.complete("hello")
            self.assertNotIn("rd_demo", str(got.exception))

    def test_effort_is_set_per_position_and_reaches_every_call(self):
        from desk import model_jobs
        pool, levels, five = self.pool, list(providers.LEVELS), list(providers.LEVELS[:5])
        self.assertEqual([pool[n].efforts for n in ("claude_opus", "claude_api_opus", "openai_api", "gpt_astra")],
                         [five] * 3 + [levels])  # ultra is Codex's own
        self.assertEqual((pool["deepseek"].efforts, pool["qwen"].efforts), (["low", "high", "max"], []))
        gemini = ["low", "medium", "high", "xhigh"]  # Antigravity's levels, and the same on Gemini's API
        self.assertEqual((pool["gemini_hydrogen"].efforts, pool["gemini_api"].efforts), (gemini, gemini))
        self.assertEqual([pool["gemini_hydrogen"].effort_for(x) for x in levels], gemini + ["xhigh", "xhigh"])
        self.assertEqual(list(pool["gemini_api"].effort_names.values()), ["Low", "Medium", "High", "XHigh"])
        self.assertEqual([pool["deepseek"].effort_for(x) for x in levels + [None]],
                         ["low", "high", "high", "high", "max", "max", None])
        self.assertEqual((pool["claude_opus"].effort_for("ultra"), pool["gpt_sol"].effort_for("ultra")), ("max", "ultra"))
        # each vendor's own names
        self.assertEqual(list(pool["claude_opus"].effort_names.values()), ["Low", "Medium", "High", "Extra", "Max"])
        self.assertEqual(list(pool["gpt_astra"].effort_names.values()), ["轻度", "中", "高", "极高", "最高", "Ultra"])
        self.assertEqual(pool["deepseek"].effort_names, {"low": "low", "high": "high", "max": "max"})
        own = providers.Provider("t", {"kind": "openai_compat", "model": "m", "base_url": "https://invalid.test",
                                       "efforts": ["low", "high"]})
        self.assertEqual([own.effort_for(x) for x in levels], ["low"] + ["high"] * 5)
        self.assertEqual(own.effort_names, {"low": "low", "high": "high"})
        self.assertEqual(providers.Provider("t", {"kind": "anthropic_api", "model": "m", "efforts": []}).efforts, [])
        # high until you change it; the holder runs at the nearest level it has; a new holder keeps the post's level
        pos = org.position("commander")
        self.assertEqual((pos["effort"], pos["effort_used"], pos["efforts"], pos["effort_names"]["high"]),
                         ("high", "high", five, "High"))
        self.server.update_effort("commander", self.server.EffortEdit(effort="medium"))
        org.update("commander", "deepseek", ["deepseek_pro"])
        pos = org.position("commander")
        self.assertEqual((pos["effort"], pos["effort_used"], pos["efforts"], pos["backups"]),
                         ("medium", "high", ["low", "high", "max"], ["deepseek_pro"]))
        for role, level in [("commander", "persistent"), ("nobody", "low")]:
            with self.assertRaises(HTTPException) as err:
                self.server.update_effort(role, self.server.EffortEdit(effort=level))
            self.assertEqual(err.exception.status_code, 422)
        # side jobs and pipeline calls, repair requests included, all carry the post's level
        pool["deepseek"].complete.side_effect = lambda prompt, **kw: '{"ok": 1}'
        model_jobs.ask("commander", None, "提问", "t-owner")
        self.assertEqual(pool["deepseek"].complete.call_args.kwargs["effort"], "medium")
        org.update("research_manager", "claude_opus", [])
        org.set_effort("research_manager", "max")
        good = {"rating": "增持", "rationale_md": "理由", "strategy_md": "策略", "claims": [], "one_liner": "增持"}
        answers = iter([json.dumps(dict(good, rating="强烈推荐")), json.dumps(good)])
        pool["claude_opus"].complete.side_effect = lambda prompt, **kw: next(answers)
        pipeline.Pipeline(self.run).call("research_manager", "research_manager", "裁决", "资料")
        self.assertEqual([c.kwargs["effort"] for c in pool["claude_opus"].complete.call_args_list], ["max", "max"])

    def test_effort_in_cli_commands_and_api_requests(self):
        cli = providers.Provider("c", {"kind": "claude_cli", "model": "claude-opus-5-5"})
        codex = providers.Provider("x", {"kind": "codex", "model": "gpt-6.3-astra"})
        cmds = []

        def fake(cmd, **kw):
            cmds.append(cmd)
            if "-o" in cmd:
                Path(cmd[cmd.index("-o") + 1]).write_text("ok", encoding="utf-8")
            return Mock(returncode=0, stdout=b'{"type":"result","result":"ok"}\n', stderr=b"")
        with patch.object(procs, "run", side_effect=fake), patch.object(providers.Provider, "binary", return_value="bin-fixture"):
            for p in (cli, codex):
                self.assertEqual((p.complete("x", effort="xhigh"), p.complete("x"), p.complete("x", effort="ultra")),
                                 ("ok", "ok", "ok"))
            self.assertEqual(codex.check_login(), {"ok": True, "message": "登录有效，GPT-6.3-Astra 可以使用。", "models": []})
        self.assertEqual([c[c.index("--effort") + 1] if "--effort" in c else None for c in cmds[:3]], ["xhigh", None, "max"])
        self.assertEqual([c[c.index("-c") + 1] for c in cmds[3:]],  # None: the source's own default; the login test: low
                         [f'model_reasoning_effort="{x}"' for x in ("xhigh", "high", "ultra", "low")])
        with patch.object(procs, "run", return_value=Mock(returncode=1, stdout=b"", stderr=b"not logged in")), \
                patch.object(providers.Provider, "binary", return_value="bin-fixture"):
            got = codex.check_login()
        self.assertEqual((got["ok"], "not logged in" in got["message"]), (False, True))
        key = {"api_key_env": "RD_UNIT_TEST_KEY", "base_url": "https://invalid.test"}
        api = providers.Provider("a", {"kind": "anthropic_api", "model": "claude-opus-5-5", **key})
        ds = providers.Provider("d", {"kind": "openai_compat", "model": "deepseek-flash", "vendor": "deepseek", **key})
        qw = providers.Provider("q", {"kind": "openai_compat", "model": "qwen-plus", "vendor": "qwen", **key})
        bodies = []

        def reply(data):
            def send(req, timeout=None):
                bodies.append(json.loads(req.data))
                return io.BytesIO(data)
            return send
        claude_ok = b'{"content":[{"type":"text","text":"ok"}],"stop_reason":"end_turn"}'
        chat_ok = b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'
        with patch.dict(os.environ, RD_UNIT_TEST_KEY="fixture-value"):
            with patch("urllib.request.urlopen", side_effect=reply(claude_ok)):
                for level in ("high", "max", None):
                    api.complete("x", effort=level)
            with patch("urllib.request.urlopen", side_effect=reply(chat_ok)):
                ds.complete("x", effort="medium")
                qw.complete("x", effort="max")
            cut = [(api, b'{"content":[{"type":"text","text":"part"}],"stop_reason":"max_tokens"}'),
                   (ds, b'{"choices":[{"message":{"content":"part"},"finish_reason":"length"}]}')]
            for p, data in cut:  # a cut-off answer is an error, so the backup gets its turn
                with patch("urllib.request.urlopen", side_effect=reply(data)), \
                        self.assertRaisesRegex(providers.ProviderError, "被截断"):
                    p.complete("x", effort="max")
        self.assertEqual([(b.get("output_config"), b["max_tokens"]) for b in bodies[:3]],
                         [({"effort": "high"}, 16000), ({"effort": "max"}, 32000), (None, 16000)])
        self.assertEqual((bodies[3]["reasoning_effort"], "reasoning_effort" in bodies[4]), ("high", False))

    def test_quota_recent_fixture(self):
        file = self.tmp / "rollout-test.jsonl"
        event = dict(timestamp="2026-12-12T00:00:00Z", payload=dict(type="token_count", rate_limits={
            "primary": dict(window_minutes=10080, used_percent=25, resets_at=1797512169),
            "secondary": dict(window_minutes=300, used_percent=50, reset_after_seconds=90)}))
        file.write_text(json.dumps(event) + "\n{" , encoding="utf-8")
        result = quota.codex_quota(self.tmp)
        self.assertEqual((result["week"]["left"], result["five_hour"]["left"]), (.75, .5))
        self.assertIn("00:01:30", result["five_hour"]["resets_at"])

    def test_quota_claude_status(self):
        with patch.dict(quota._CLAUDE, clear=True):
            quota.remember_claude({"type": "rate_limit_event", "rate_limit_info": {
                "status": "allowed", "rateLimitType": "five_hour", "resetsAt": 1797512169}})
            quota.remember_claude({"type": "rate_limit_event", "rate_limit_info": {
                "status": "allowed_warning", "rateLimitType": "seven_day", "utilization": 0.8}})
            row = next(r for r in quota.vendors(["claude"], {}) if r["vendor"] == "claude")
        self.assertEqual((row["five_hour"]["left"], row["five_hour"]["status"]), (None, "allowed"))
        self.assertTrue(row["five_hour"]["resets_at"])
        self.assertEqual(row["week"]["status"], "allowed_warning")
        self.assertAlmostEqual(row["week"]["left"], .2)

    def test_chat_routing_and_typing_pair(self):
        self.assertEqual(room.route("debate", []), ["research_manager"])
        self.assertEqual(room.route("all", ["equity"]), ["equity"])
        self.assertEqual(len(room.route("all", ["*"])), 17)
        with self.assertRaises(HTTPException) as err:
            self.server.chat(self.run.id, self.server.Chat(text="test", to=list(org.POSITIONS)[:5]))
        self.assertEqual(err.exception.status_code, 422)
        result = room.chat(self.run, "回答", "committee", ["equity"], "deep")
        self.drain()
        events = self.run.events(result["seq"])
        self.assertEqual({e["channel"] for e in events}, {"committee"})
        self.assertEqual([e["who"] for e in events if e["kind"] == "working"], [e["who"] for e in events if e["kind"] == "chat"])
        self.assertEqual(len(events), 6)
        self.assertFalse(self.run.claims())

    def test_no_cross_vendor_chat_fallback(self):
        for name in ("claude_opus", "claude_api_opus"):
            self.pool[name].available.return_value = False, "请登录"
        result = room.chat(self.run, "问题", "all", ["equity"], "brief")
        self.drain()
        start, end = self.run.events(result["seq"])
        self.assertEqual((start["who"], end["kind"]), (end["who"], "error"))
        self.assertIn("股票研究专家", end["text"])
        self.assertFalse(self.calls)

    def test_chat_tasks_approval_review(self):
        self.run.event("user", "user_msg", "整理任务", channel="research")
        room.to_tasks(self.run, "research")
        self.drain()
        proposed = ledger.read(self.run)["tasks"][0]
        self.assertEqual(proposed["origin"], "chat")
        self.server.approve_task(self.run.id, proposed["id"])
        self.drain()
        task, review = ledger.read(self.run)["tasks"]
        self.assertEqual(task["status"], "done")
        self.assertEqual(review["parent"], task["id"])
        self.assertEqual(review["status"], "done")
        self.assertEqual(task["review"], dict(status="objected", task=review["id"], findings=["F-001"]))
        self.assertEqual(self.run.claims()[0]["task"], task["id"])
        self.assertEqual(ledger.read(self.run)["decisions"][0]["kind"], "tasks")
        with self.assertRaises(HTTPException):
            self.server.approve_task(self.run.id, task["id"])
        with self.assertRaises(jobs.Conflict):
            room.to_tasks(self.run, "research")

    def test_compute_uses_work_folder_and_registers_source(self):
        task = self.server.create_task(self.run.id, self.server.TaskCreate(title="重算", owner="equity", kind="compute", approve=True))
        self.drain()
        folder = self.run.dir / "work" / task["id"]
        self.assertTrue(all((folder / f).is_file() for f in ("result.md", "result.json", "calc.py")))
        source = self.run.sources()[0]
        self.assertEqual((source["kind"], source["file"]), ("计算", f"work/{task['id']}/result.md"))
        self.assertEqual(ledger.read(self.run)["tasks"][0]["sources"], [source["id"]])
        self.assertIn("codex_engineer", [a[0] for a in self.calls])

    def test_revise_guard_and_fake_report(self):
        self.run.set(status="running")
        with self.assertRaises(HTTPException) as err:
            self.server.revise(self.run.id, self.server.Revision())
        self.assertEqual(err.exception.status_code, 409)
        self.run.set(status="done")
        self.run.save_role_output("portfolio_manager", {"rating": "增持"})
        with patch("desk.render.build") as build:
            room.revise(self.run, "加入新结论")
            self.drain()
            build.assert_called_once()
        self.assertEqual(self.run.state()["result"]["rating"], "持有")
        self.assertEqual(ledger.read(self.run)["decisions"][-1]["kind"], "revision")
        self.assertEqual([e["kind"] for e in self.run.events()][-2:], ["report", "done"])

    def test_inbox_badges_actions_and_live_triggers(self):
        for status in ("paused", "blocked", "failed", "interrupted"):
            r = Run.create({"symbol": "TEST"})
            r.set(status=status, waiting_after="plan", stage="plan")
        self.run.set(result=dict(one_liner="判断", plan=dict(entries=[{"price": 8}], stop={"price": 7})))
        room.propose(self.run, dict(title="待批准", owner="equity"))
        c = self.run.add_claims("equity", "ideas", [dict(text="结论")])[0]
        f = self.run.add_objection(c["id"], "复核员", "理由", level="blocking")
        ledger.new_task(self.run, "equity", "重审", kind="analysis", status="done",
                        review=dict(status="objected", findings=[f["fid"]], task="T-999"))
        self.mock(prices, "series", lambda symbols: {"TEST": {"last": 7.5, "last_date": "2026-12-12"}})
        snap = inbox.snapshot()
        self.assertEqual({x["kind"] for x in snap["items"]}, {"gate", "blocked", "failed", "interrupted", "tasks", "rework", "trigger"})
        for item in snap["items"]:
            self.assertTrue(item["actions"][0]["url"].startswith(("/api/", "#/")))
        self.assertEqual(self.server.hub()["needs_you"], snap["count"])
        self.assertEqual(self.server.project_detail(self.pid)["needs_you"], snap["count"])
        view = dashboard.project_view(projects.get(self.pid), [r for r in Run.all() if r["id"] == self.run.id], True)
        self.assertEqual(view["latest"]["one_liner"], "判断")
        self.assertEqual([t["hit"] for t in view["triggers"]], [True, False])

    def test_today_crud(self):
        row = today.edit("add", text="阅读", tag="研究")["items"][0]
        self.assertTrue(today.edit("patch", row["id"], done=True)["items"][0]["done"])
        self.assertEqual(today.edit("clear")["items"], [])
        row = today.edit("add", text="复核", tag="")["items"][0]
        self.assertEqual(today.edit("delete", row["id"])["items"], [])

    def test_commander_suggestions_and_archive(self):
        mid = commander.post("今天做什么")["id"]
        self.drain()
        m = commander.read(mid-1)["messages"][0]
        self.assertEqual((m["status"], m["actions"][0]["type"]), ("done", "add_today"))
        self.assertEqual(today.read()["items"], [])
        self.assertEqual(self.calls[-1][2], f"@commander/{mid}")
        commander.clear()
        self.assertFalse(commander.read()["messages"])
        self.assertEqual(len(list((config.DATA / "commander-archive").glob("*.json"))), 1)

    def test_stop_all_includes_commander_and_chat(self):
        entered = threading.Barrier(3)
        release = threading.Event()
        def wait(*args, **kwargs):
            entered.wait(timeout=5)
            release.wait(timeout=5)
            return '{"reply_md":"test"}'
        self.pool["claude_opus"].complete.side_effect = wait
        seq = room.chat(self.run, "问题", "all", ["equity"], "brief")["seq"]
        mid = commander.post("问题")["id"]
        try:
            entered.wait(timeout=5)
            stopped = self.server.stop_all()["stopped"]
            self.assertEqual(set(stopped), {self.run.id, f"{self.run.id}/chat-{seq}", f"@commander/{mid}"})
        finally:
            release.set()
        self.drain()
        self.assertEqual(self.run.state()["status"], "done")
        self.assertEqual(commander.read()["messages"][-1]["status"], "error")
        self.assertEqual(self.run.events()[-1]["kind"], "error")

    def test_performance_and_trading_day_rules(self):
        day = date.today() - timedelta(days=35)
        dates = [(day + timedelta(days=i)).isoformat() for i in range(36) if (day + timedelta(days=i)).weekday() < 5]
        self.run.update(lambda s: s["spec"].update(date=dates[0]))
        self.run.set(result={"rating": "增持", "fair_value": {"low": 10, "high": 11}}, independent_review=True,
                     checks={"numbers": 2, "numbers_found": 1}, coverage={"numbers": 4, "marked": 3})
        self.mock(prices, "series", lambda symbols: {sym: {"dates": dates, "close": [10]*(len(dates)-1) + [12 if sym == "TEST" else 11]}
                                                    for sym in symbols})
        for _ in range(3):
            ledger.new_task(self.run, "equity", "研究", model="测试", vendor="claude", status="done",
                            review=dict(status="passed", task=None, findings=[]))
        c = self.run.add_claims("equity", "ideas", [dict(text="结论")])[0]
        self.run.add_objection(c["id"], "挑战者", "反例", severity="致命")
        claims = self.run.claims()
        claims[0]["objections"][0]["ruling"] = "成立"
        self.run.save_claims(claims)
        ledger.new_task(self.run, "challenger", "复核", model="测试", vendor="gpt", status="done")
        self.server.feedback(self.run.id, self.server.Feedback(task="T-001", value=1))
        report = performance.report(self.pid)
        pos = next(p for p in report["positions"] if p["id"] == "equity")
        self.assertEqual((pos["done"], pos["feedback"], pos["standing"], pos["reworked"]), (3, 1, "strong", 1))
        self.assertEqual(report["recognition"][0]["vendor"], "gpt")
        self.assertEqual(report["recognition"][0]["project_name"], "样例")
        record = report["track_record"][0]
        self.assertEqual((record["days"], record["verdict"]), (len(dates)-1, "hit"))
        self.assertAlmostEqual(record["excess"], .1)
        self.assertEqual(report["objectives"][0]["items"][0]["value"], .5)
        for rating, days, excess, expected in [("减持", 19, -.1, "too_early"), ("卖出", 20, -.1, "hit"),
                                              ("持有", 20, .05, "hit"), ("持有", 20, .051, "miss"), ("买入", 20, 0, "miss")]:
            self.assertEqual(performance.verdict(rating, days, excess), expected)

    def test_repository_search_and_cap(self):
        self.run.set(report={"html": "report/report.html"}, result={"rating": "持有"})
        self.run.add_source("公告", "交易所", now()[:10], text="Example Text")
        found = repository.search("example", self.pid)
        self.assertEqual(found["sources"][0]["project_name"], "样例")
        self.assertEqual(repository.search("test")["reports"][0]["run"], self.run.id)
        self.assertEqual(repository.search("missing")["total_sources"], 0)
        _write_json(self.run.dir / "sources.json", [dict(id=f"S{i}", title="公告") for i in range(205)])
        data = repository.search()
        self.assertEqual((len(data["sources"]), data["total_sources"]), (200, 205))

    def test_repository_searches_report_text(self):
        (self.run.dir / "report").mkdir(exist_ok=True)
        page = self.run.dir / "report/report.html"
        page.write_text("<html><style>.x{}</style><body><h2>业绩</h2><p>前三季度净息差 <b>1.82</b><span>%</span>"
                        '<sup class="mk src"><a href="#src-S10">S10</a></sup>，同比下降。</p>'
                        "<script>var 隐藏 = 1;</script></body></html>", encoding="utf-8")
        self.run.set(report={"html": "report/report.html"}, result={"rating": "持有"})
        hit = repository.search("净息差")["reports"]
        self.assertEqual(hit[0]["run"], self.run.id)
        self.assertIn("净息差 1.82%，同比下降", hit[0]["snippet"])
        self.assertEqual(repository.search("隐藏")["reports"], [])
        page.write_text("<p>改成了别的内容</p>", encoding="utf-8")
        os.utime(page, (time.time() + 5, time.time() + 5))
        self.assertEqual(repository.search("净息差")["reports"], [])

    def test_all_api_routes_authenticated_except_health_and_connect(self):
        # /api/connect trades a one-time code from start.bat for the token, so it cannot ask for the token itself.
        routes = [r for r in self.server.app.routes if r.path.startswith("/api/")]
        for r in routes:
            self.assertEqual(any(d.call == self.server.auth for d in r.dependant.dependencies),
                             r.path not in ("/api/health", "/api/connect"), r.path)

    def test_price_cache_and_bounded_wait(self):
        release = threading.Event()
        began = threading.Event()
        def refresh(sym):
            began.set()
            release.wait(timeout=5)
        data = {"TEST": dict(last=10, last_date="2026-12-10", updated=time.time())}
        _write_json(config.DATA / "prices.json", data)
        with patch.object(prices, "_refresh", side_effect=refresh) as fetch, patch.object(prices, "_PENDING", {}):
            self.assertEqual(real_series(["TEST"])["TEST"]["last"], 10)
            fetch.assert_not_called()
            data["TEST"]["updated"] = 0
            _write_json(config.DATA / "prices.json", data)
            start = time.monotonic()
            try:
                self.assertEqual(real_series(["TEST"])["TEST"]["last"], 10)
                self.assertTrue(began.is_set())
                self.assertLess(time.monotonic() - start, 2.6)
            finally:
                release.set()
                prices._PENDING["TEST"].result(timeout=1)
            fetch.assert_called_once_with("TEST")

    def test_price_worker_uses_configured_python(self):
        def fake(cmd, **kwargs):
            self.assertEqual(cmd[0], str(config.path("ta_python")))
            _write_json(Path(cmd[-1]), {cmd[3]: dict(dates=["2026-12-10"], close=[12.5])})
            return Mock(returncode=0)
        with patch.object(procs, "run", side_effect=fake):
            prices._refresh("TEST")
        self.assertEqual(real_series(["TEST"])["TEST"]["last"], 12.5)

    def test_active_and_queued_stop_then_chat(self):
        self.run.set(status="paused")
        other = Run.create(dict(symbol="ABC"))
        self.assertEqual(set(self.server.stop_all()["stopped"]), {self.run.id, other.id})
        self.assertEqual(self.run.state()["status"], "stopped")
        self.assertEqual(self.run.events()[-1]["text"], "已被你停止")
        result = room.chat(self.run, "继续讨论", "all", ["quant"], "brief")
        self.drain()
        self.assertEqual(self.run.events(result["seq"])[-1]["kind"], "chat")

    def test_same_vendor_backup_and_reject(self):
        self.pool["claude_opus"].available.return_value = False, "未登录"
        seq = room.chat(self.run, "讨论", "all", ["equity"], "brief")["seq"]
        self.drain()
        ev = self.run.events(seq)[-1]
        self.assertEqual(ev["vendor"], "claude")
        self.assertEqual(self.calls[-1][0], "claude_api_opus")
        task = room.propose(self.run, dict(title="建议", owner="quant"))
        self.server.reject_task(self.run.id, task["id"])
        self.assertEqual(room.get_task(self.run, task["id"])["status"], "rejected")
        self.assertEqual(ledger.read(self.run)["decisions"][-1]["refs"], [task["id"]])

    def test_stop_working_task_ignores_late_answer(self):
        entered, release = threading.Event(), threading.Event()
        def pause(*args, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return '{"result_md":"late","claims":[{"text":"late"}]}'
        self.pool["claude_opus"].complete.side_effect = pause
        task = self.server.create_task(self.run.id, self.server.TaskCreate(title="任务", owner="equity", approve=True))
        try:
            self.assertTrue(entered.wait(timeout=5))
            self.server.cancel(self.run.id)
            self.assertEqual(room.get_task(self.run, task["id"])["status"], "stopped")
        finally:
            release.set()
        self.drain()
        self.assertEqual(self.run.state()["status"], "done")
        self.assertFalse(self.run.claims())

    def test_review_tolerates_inconsistent_verdict(self):
        reply = {"verdict": "通过", "findings": [{"claim_id": "C-EQ-1", "severity": "重要", "text": "证据不足"},
                                                  {"claim_id": "C-XX-9", "text": "顺带一提"}]}
        default = self.pool["gpt_astra"].complete.side_effect
        self.pool["gpt_astra"].complete.side_effect = lambda prompt, **kw: (
            json.dumps(reply, ensure_ascii=False) if "独立复核以下任务" in prompt else default(prompt, **kw))
        task = self.server.create_task(self.run.id, self.server.TaskCreate(title="分析", owner="equity", approve=True))
        self.drain()
        done = room.get_task(self.run, task["id"])
        self.assertEqual((done["review"]["status"], len(done["review"]["findings"])), ("objected", 1))
        review = room.get_task(self.run, done["review"]["task"])
        self.assertEqual(review["status"], "done")
        self.assertIn("顺带一提", review["result_md"])
        self.assertEqual([o["fid"] for c in self.run.claims() for o in c["objections"]], done["review"]["findings"])

    def test_clone_compute_artifacts(self):
        task = self.server.create_task(self.run.id, self.server.TaskCreate(title="计算", owner="equity", kind="compute", approve=True))
        self.drain()
        pid = projects.create("克隆", "", "沙盒")["id"]
        projects.next_id(pid, "T")
        copy = projects.clone(self.run, pid)
        rows = ledger.read(copy)["tasks"]
        self.assertEqual(rows[0]["id"], "T-002")
        self.assertEqual(rows[1]["parent"], "T-002")
        self.assertIn("2", copy.source_text("S1"))
        self.assertTrue((copy.dir / "work/T-002/calc.py").is_file())
        self.assertTrue((self.run.dir / "work" / task["id"] / "calc.py").is_file())

    def test_render_snapshot_publishes_after_success(self):
        def worker(cmd, **kwargs):
            folder = Path(cmd[3])
            self.assertEqual(kwargs["owner"], self.run.id + "/revise")
            (folder / "report").mkdir()
            _write_json(folder / "report/report.json", {"title": "新版"})
            state = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            state["report"] = {"final": True}
            _write_json(folder / "run.json", state)
            return Mock(returncode=0)
        with patch.object(procs, "run", side_effect=worker):
            render.build(self.run, self.run.id + "/revise", True)
        self.assertEqual(self.server.report_json(self.run.id)["title"], "新版")
        self.assertTrue(self.run.state()["report"]["final"])

    def test_locked_report_pdf_is_saved_under_another_name(self):
        def worker(cmd, **kwargs):
            folder = Path(cmd[3])
            (folder / "report").mkdir()
            (folder / "report/报告.pdf").write_bytes(b"%PDF-new")
            state = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            state["report"] = {"final": True, "pdf": "report/报告.pdf"}
            _write_json(folder / "run.json", state)
            return Mock(returncode=0)
        real = render.replace_file
        def replace(src, dst, attempts=40):
            if Path(dst).name == "报告.pdf":
                raise PermissionError(13, "open in a PDF viewer")
            real(src, dst, attempts)
        with patch.object(procs, "run", side_effect=worker), patch.object(render, "replace_file", side_effect=replace):
            render.build(self.run, self.run.id + "/revise", True)
        pdf = self.run.state()["report"]["pdf"]
        self.assertRegex(pdf.replace("\\", "/"), r"^report/报告-\d{6}\.pdf$")
        self.assertEqual((self.run.dir / pdf).read_bytes(), b"%PDF-new")
        self.assertTrue(any("正被其他程序打开" in w for w in self.run.state()["warnings"]))

    def test_recover_pairs_orphan_chat_once(self):
        self.run.event("bull~chat3", "working", "开始", channel="all", mode="brief", role="bull", reply_to=3)
        room.recover(self.run)
        room.recover(self.run)
        events = [e for e in self.run.events() if e["who"] == "bull~chat3"]
        self.assertEqual([e["kind"] for e in events], ["working", "error"])

    def test_project_state_contract_and_client(self):
        from clients.research_desk_client import Desk
        state = self.server.run_state(self.run.id)
        self.assertEqual(len(state["holders"]), 19)
        self.assertEqual(self.server.metadata()["channels"][0]["lead"], "portfolio_manager")
        self.assertEqual(set(state["ledger"]["findings"]), {"open_blocking", "open_advisory", "total"})
        desk = Desk(token="fixture")
        with patch.object(desk, "_req", return_value={"id": "T-001"}) as request:
            desk.create_task("abc", "研究", "equity", approve=True)
            self.assertEqual(request.call_args.args[:2], ("POST", "/api/runs/abc/tasks"))
            self.assertTrue(request.call_args.args[2]["approve"])


class ReportLayoutTest(unittest.TestCase):
    """Report pieces that decide whether the PDF keeps its size and its text."""

    def test_only_tables_with_seven_columns_are_wide(self):
        from desk.report import build
        narrow = "| 输入 | 取值 | 依据与口径 |\n|---|---|---|\n| 无风险利率 | 1.8% | " + "很长的说明" * 30 + " |\n"
        wide = "|" + "|".join(f" {y} " for y in ["项目", *range(2020, 2027)]) + "|\n" + "|---" * 8 + "|\n" + "| 收入 |" + " 1 |" * 7 + "\n"
        out = build.md(narrow + "\n" + wide)
        tables = out.split("</table>")
        self.assertIn("<table>", tables[0])
        self.assertNotIn('class="wide"', tables[0])
        self.assertIn('<table class="wide">', tables[1])

    def test_source_links_only_for_web_addresses(self):
        from desk.report import build
        self.assertIn('target="_blank" rel="noopener noreferrer"', build.source_link("https://example.com/a?b=1&c=2"))
        self.assertIn("&amp;", build.source_link("https://example.com/a?b=1&c=2"))
        bad = build.source_link("javascript:alert(1)")
        self.assertNotIn("<a ", bad)
        self.assertIn("javascript:alert(1)", bad)
        self.assertEqual(build.source_link(None), "")

    def test_report_allows_only_its_own_script(self):
        import base64
        import hashlib
        from desk.report import build
        digest = base64.b64encode(hashlib.sha256(build.FIT_JS.encode("utf-8")).digest()).decode("ascii")
        rules = dict(r.strip().split(" ", 1) for r in build.CSP.split(";") if r.strip())
        self.assertEqual(rules["script-src"], f"'sha256-{digest}'")  # no inline script but this one
        self.assertEqual(rules["default-src"], "'none'")  # and nothing from outside, remote images included

    def test_chart_notes_fit_their_column(self):
        from desk.report import charts
        note = "仅对已有低配仓位执行。最多买入标准配置的一半，剩余等待新财报重估后再定。"
        lines = charts.fit_lines(note, 9, 104, 2)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(charts.tw(line, 9) <= 104 for line in lines))
        self.assertTrue(lines[-1].endswith("…"))
        self.assertEqual(charts.fit_lines("第一批回补 40.57", 10, 104, 1), ["第一批回补 40.57"])
        self.assertEqual(charts.fit_lines("", 9, 104), [])
        tops = charts.stack([100, 101, 102], [37, 37, 13], 32, 316)
        self.assertTrue(all(b >= a + h + 3 - 1e-9 for a, b, h in zip(tops, tops[1:], [37, 37])))
        bottom = charts.stack([300, 301], [37, 37], 32, 316)
        self.assertLessEqual(bottom[-1] + 37, 316)
        self.assertGreaterEqual(bottom[0], 32)

    def test_price_chart_labels_stay_inside(self):
        import re
        from desk.report import charts
        dates = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(200)]
        closes = [38 + (i % 17) * 0.3 for i in range(200)]
        levels = [(40.57, "第一批回补 40.57", "仅对已有低配仓位执行。最多买入标准配置的一半。"),
                  (38.94, "第二批回补 38.94", "首批已执行或现仓已达首档上限时，等待新财报重估。"),
                  (38.58, "止损 38.58", "收盘跌破 38.58 元，撤销全部挂单并减仓。")]
        svg = charts.fig_price(dates, closes, levels, dates[-1], "招商银行")
        width, height = map(float, re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
        for x, y, size, text in re.findall(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*font-size="([\d.]+)"[^>]*>([^<]*)<', svg):
            if float(x) >= 548:
                self.assertLessEqual(float(x) + charts.tw(text, float(size)), width, text)
                self.assertLessEqual(float(y), height, text)
