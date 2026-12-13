"""Interface language: the server's own words in English (desk/i18n.py) and the UI's (desk/ui/js/en.js).
Offline: no model, no network; the server is called in-process, on a throwaway desk folder."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.responses import JSONResponse

from desk import config, ground, i18n, i18n_en, onboarding, org, providers
from desk.store import STAGE_ZH

UI = Path(__file__).resolve().parents[1] / "desk" / "ui" / "js"
HAN = re.compile(r"[㐀-䶿一-鿿]")


def chinese_left(value, mode=0, path="") -> list[str]:
    """Interface strings (under i18n.KEYS) that a translation left with Chinese in them."""
    if isinstance(value, str):
        return [f"{path}: {value}"] if mode and HAN.search(value) else []
    if isinstance(value, list):
        return [x for v in value for x in chinese_left(v, mode, path + "[]")]
    if isinstance(value, dict):
        return [x for k, v in value.items()
                for x in chinese_left(v, 2 if mode == 2 or k in i18n.DEEP else 1 if k in i18n.KEYS else 0, f"{path}.{k}")]
    return []


class TranslateTest(unittest.TestCase):
    def test_sentences(self):
        for zh, en in [
            ("可用", "Available"),
            ("已被你停止", "Stopped by you"),
            ("Frame 立题：开始", "Frame: started"),
            ("研究总监 开始工作（GPT-6.3-Astra · 联网）", "Research Director started work (GPT-6.3-Astra · web)"),
            ("复核员 提出 1 条异议", "Reviewer raised 1 objection"),
            ("挑战者 提出 3 条异议", "Challenger raised 3 objections"),
            ("多方分析师 完成", "Bull Researcher finished"),
            ("取证完成：37 份来源", "Evidence gathered: 37 sources"),
            ("新研究：600036.SS（自动）", "New research: 600036.SS (automatic)"),
            ("运行：同业指标（按估值设定）", "Running: Peer metrics (per the valuation setup)"),
            ("收益与风险（对 沪深 300 ETF）", "Returns and risk (vs CSI 300 ETF)"),
            ("复核完成：有异议", "Review done: objections"),
            ("F-3 裁决成立", "F-3 ruled upheld"),
            ("CNY 没有无风险利率，DCF 输入跳过（在规格卡填 rf，或让网络检索补上）",
             "CNY has no risk-free rate; DCF inputs skipped (fill in rf on the spec card, or let web search find it)"),
            ("思考强度只能是 low、medium、high", "Effort must be one of low, medium, high"),
            ("沙盒检查未通过：能读到研究台的数据目录；联网代理没有启用",
             "Sandbox check failed: can read the desk's data folder; the network proxy is not on"),
            ("通义千问 Plus", "Qwen Plus"),
            ("https://example.com/[已隐藏]/", "https://example.com/[hidden]/"),
        ]:
            self.assertEqual(i18n.tr(zh), en, zh)

    def test_lists_translate_only_whole(self):
        self.assertEqual(i18n.tr("claude_opus：可用；gpt_astra：未配置此来源"),
                         "claude_opus: Available; gpt_astra: This source is not configured")
        self.assertEqual(i18n.tr("修改规格卡：peers、rf、备注"), "Edited the spec card: peers, rf, notes")
        # A model's sentence with the same punctuation is never half translated, even with a role name in it.
        for text in ["参与者：复核员、挑战者", "结论：可用；但仍需复核"]:
            self.assertEqual(i18n.tr(text), text)

    def test_model_text_stays(self):
        claim = "持有。现价42.51元[S19]暂缓增持，满配者维持原仓；已有低配者经营达标后，先按40.57元[计算]限价回补。"
        self.assertEqual(i18n.tr(claim), claim)
        long = "复核员 提出 1 条异议" + "。" * i18n.MAX_LEN
        self.assertEqual(i18n.tr(long), long)
        # The desk's sentence shapes with someone else's words where a position or a stage belongs.
        for text in ["估值部分 完成", "状态：完成", "我们正在回答", "现金流 失败：数据不足"]:
            self.assertEqual(i18n.tr(text), text)

    def test_what_people_said_stays(self):
        said = [{"kind": "user_msg", "who": "user", "text": "继续"}, {"kind": "chat", "who": "director~chat", "text": "通过"},
                {"role": "user", "text": "研究", "status": "done"}, {"id": "a1", "done": False, "text": "复核"}]
        got = i18n.translate({"events": said, "items": said}, "en")
        self.assertEqual([x["text"] for x in got["events"]], ["继续", "通过", "研究", "复核"])
        self.assertEqual(got["items"][2]["status"], "done")
        self.assertEqual(i18n.translate({"kind": "stopped", "text": "已被你停止"}, "en")["text"], "Stopped by you")
        self.assertEqual(i18n.translate({"role": "assistant", "status": "error", "text": "已被你停止"}, "en")["text"],
                         "Stopped by you")

    def test_compared_values_stay(self):
        """The UI compares or sends back these values: a translation never touches them, only interface text."""
        row = {"kind": "个股", "tag": "研究", "severity": "重要", "importance": "决定性", "ruling": "成立", "stance": "接受",
               "rating": "持有", "source": "厂商未提供", "horizon": "6–12 个月", "verdict": "有误", "zh": "立题",
               "name": "研究", "status": "可用", "by": "复核员", "warnings": ["岗位不可用"], "effort_names": {"max": "最高"},
               "objections": [{"severity": "致命", "by": "挑战者", "ruling_note": "投委会主席裁决"}]}
        got = i18n.translate(row, "en")
        self.assertEqual({k: got[k] for k in ("kind", "tag", "severity", "importance", "ruling", "stance", "rating",
                                              "source", "horizon", "verdict", "zh")},
                         {k: row[k] for k in ("kind", "tag", "severity", "importance", "ruling", "stance", "rating",
                                              "source", "horizon", "verdict", "zh")})
        self.assertEqual((got["name"], got["status"], got["by"], got["warnings"], got["effort_names"]),
                         ("Research", "Available", "Reviewer", ["A position is unavailable"], {"max": "Max"}))
        self.assertEqual(got["objections"], [{"severity": "致命", "by": "Challenger", "ruling_note": "Ruled by the chair"}])

    def test_chinese_by_default(self):
        row = {"status": "可用"}
        self.assertIs(i18n.translate(row), row)  # no request asked for English
        self.assertIs(i18n.translate(row, "zh"), row)
        self.assertEqual((i18n.pick(b"en"), i18n.pick("en-US"), i18n.pick(b"zh"), i18n.pick(None)), ("en", "en", "zh", "zh"))

    def test_templates_are_sound(self):
        for zh, en in i18n_en.table().items():
            parts = set(re.findall(r"\{(\w+)\}", zh))
            if callable(en):
                for n in ("1", "2"):
                    out = en({p: n for p in parts})
                    self.assertNotIn("{", out, zh)
            else:
                self.assertLessEqual(set(re.findall(r"\{(\w+)\}", en)), parts, zh)
                self.assertFalse(HAN.search(en), zh)
        for zh in ("成立", "驳回"):  # rulings: translated inside a sentence, never as a value the UI compares
            self.assertIn(zh, i18n_en.PARAMS)
            self.assertNotIn(zh, i18n_en.EN)

    def test_engineer_failures(self):
        reason = "result.json 是空的；没有写出 result.md"
        self.assertEqual(i18n.tr(f"6 轮内没有算出结果，最后一轮：{reason}"),
                         "No result within 6 rounds; last round: result.json is empty; result.md was not written")
        self.assertEqual(i18n.tr("a/b.py：这是 Windows 的保留设备名"), "a/b.py: This is a reserved Windows device name")

    def test_signin_window_in_english(self):
        import io

        from desk import signin
        with patch.dict("os.environ", {"RESEARCH_DESK_LANG": "en", "RESEARCH_DESK_LOGIN_DIR": "D:/desk/agents/codex",
                                       "RESEARCH_DESK_LOGIN_CLI": "Codex"}), \
                patch.object(signin, "_title"), patch.object(signin.subprocess, "call", return_value=0), \
                patch.object(signin.time, "sleep"), patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(signin.main(["Research Desk · sign in to Codex", "--", "codex-fixture", "login"]), 0)
        self.assertIn("The Codex on your own computer is not affected.", out.getvalue())
        self.assertIn("Signed in.", out.getvalue())
        self.assertFalse(HAN.search(out.getvalue()))

    def test_the_desks_words_have_english(self):
        """What the desk shows from its own tables: positions, duties, units, channels, stages, effort levels,
        vendors, set-up hints, the stages' names and benchmarks."""
        self.assertEqual(chinese_left(i18n.translate(org.meta(), "en")), [])
        words = [org.NOT_SET, *STAGE_ZH.values(), *providers.EFFORT_NAMES["gpt"].values(), *ground.BENCH_ZH.values(),
                 *onboarding.INSTALL.values(), *onboarding.WHAT.values()]
        self.assertEqual([w for w in words if HAN.search(i18n.tr(w))], [])


class ServerTest(unittest.TestCase):
    """The API itself: JSON, errors, every route."""

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        shutil.copyfile(config.ROOT / "config.example.toml", tmp / "config.example.toml")
        (tmp / "local.toml").write_text("[paths]\nruns_dir = " + json.dumps(str(tmp / "runs")) + "\n", encoding="utf-8")
        (tmp / "fixture-token").write_text("rd_fixture", encoding="utf-8")
        for key, value in (("ROOT", tmp), ("CONFIG", tmp / "local.toml"), ("DATA", tmp / "data"),
                           ("TOKEN_FILE", tmp / "fixture-token")):
            stack.enter_context(patch.object(config, key, value))
        config.settings.cache_clear()
        self.addCleanup(config.settings.cache_clear)
        from desk import connect, server
        stack.enter_context(patch.object(connect, "_FAILED", [0]))
        self.server = server

    def call(self, method, path, body=None, lang=None):
        sent = []
        payload = [{"type": "http.request", "body": json.dumps(body).encode() if body is not None else b""}]

        async def receive():
            return payload.pop(0) if payload else {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        headers = [(b"host", b"127.0.0.1:8765"), (b"content-type", b"application/json"),
                   (b"authorization", b"Bearer rd_fixture")] + ([(b"x-desk-lang", lang.encode())] if lang else [])
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "headers": headers,
                 "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8765)}
        asyncio.run(self.server.app(scope, receive, send))
        status = next(m["status"] for m in sent if m["type"] == "http.response.start")
        return status, json.loads(b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"))

    def test_errors_in_the_language_asked(self):
        status, got = self.call("POST", "/api/connect", {"code": "not-a-code"}, lang="en")
        self.assertEqual(status, 403)
        self.assertTrue(got["detail"].startswith("This connect link is no longer valid"), got)
        self.assertTrue(self.call("POST", "/api/connect", {"code": "not-a-code"})[1]["detail"].startswith("这个连接链接已经失效"))

    def test_json_in_the_language_asked(self):
        status, got = self.call("GET", "/api/meta", lang="en")
        self.assertEqual(status, 200)
        self.assertEqual((got["positions"]["director"]["name"], got["units"][0]["name"], got["channels"][0]["name"]),
                         ("Research Director", "Research team", "Everyone"))
        self.assertEqual(chinese_left(got), [])
        self.assertEqual(self.call("GET", "/api/meta")[1]["positions"]["director"]["name"], "研究总监")

    def test_every_route_answers_through_deskjson(self):
        from fastapi.routing import APIRoute
        plain = {"/api/runs/{run_id}/report.json"}  # the report itself: the research, never translated
        for route in self.server.app.routes:
            if isinstance(route, APIRoute):
                want = JSONResponse if route.path in plain else i18n.DeskJSON
                self.assertIs(getattr(route.response_class, "value", route.response_class), want, route.path)
                # FastAPI skips the response class for a route with a response model (a return type): no translation.
                self.assertIsNone(route.response_field, route.path)


class UITest(unittest.TestCase):
    """desk/ui/js: every sentence the UI shows has English, and no Chinese is left outside t()."""
    # Chinese the UI code keeps on purpose: values it compares or sends back, matchers, its own language names.
    KEPT = {"　", "、", "，、", "：", "中", "中文", "语言", "投研", "元", "港元", "美元", "个月", "年", "立题", "取证", "专家",
            "决策", "成稿", "核验", "买入", "增持", "持有", "减持", "卖出", "通义", "智谱", "推断", "计算", "数据", "网络",
            "沙盒", "研究", "生活", "厂商未提供", "完成", "已被你停止", "没有无风险利率", "分析师", "已", "批准", "拒绝",
            "致命", "重要", "次要", "决定性", "成立", "驳回", "投委会主席"}

    def scripts(self):
        return [f for f in sorted(UI.glob("*.js")) if f.name != "en.js"]

    def test_every_ui_sentence_has_english(self):
        en = {json.loads(f'"{m}"') for m in re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', (UI / "en.js").read_text("utf-8"), re.M)}
        used = {json.loads(f'"{m}"') for f in self.scripts()
                for m in re.findall(r'\bt\(\s*"((?:[^"\\]|\\.)*)"', f.read_text("utf-8"))}
        self.assertGreater(len(used), 500)
        self.assertEqual(sorted(used - en), [])

    def test_no_chinese_outside_t(self):
        call = re.compile(r'\bt\(\s*"(?:[^"\\]|\\.)*"|\btv\(\s*"[^"]*"\s*,\s*"(?:[^"\\]|\\.)*"')
        left = {}
        for f in self.scripts():
            text = re.sub(r"/\*.*?\*/", "", f.read_text("utf-8"), flags=re.S)
            for n, line in enumerate(text.splitlines(), 1):
                if line.strip().startswith("//"):
                    continue
                for run in re.findall(r"[　-〿一-鿿＀-￯]+", call.sub("", re.sub(r"(^|\s)//\s.*$", "", line))):
                    if run not in self.KEPT:
                        left.setdefault(run, f"{f.name}:{n}")
        self.assertEqual(left, {}, "wrap these in t() (and add English to en.js), or keep them in KEPT on purpose")


if __name__ == "__main__":
    unittest.main()
