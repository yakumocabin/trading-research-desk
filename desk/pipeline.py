"""The flow: Frame -> Ground -> Ideas -> Plan -> Build -> Verify.

Frame   研究总监立题，生成规格卡（标的、同业、方法、要查的外部事实）。
Ground  网络研究员查外部事实；skill 的数据与计算脚本取证；每份输出登记为来源 S#。
Ideas   股票研究先定估值设定 -> 估值工具运行 -> 四位专家并行出报告。
Plan    多空辩论 -> 研究经理 -> 交易员。
Build   风控辩论 -> 论点检验 -> 组合经理 -> 报告初稿（HTML + PDF）。
Verify  机器核对数字与算式 -> Reviewer 与 Challenger（另一家模型）独立复核 -> 作者回应 -> 裁决 -> 必要时修订 -> 定稿。

Gated mode pauses after each stage until /advance. A role whose output is already saved is not run again,
so an interrupted run resumes where it stopped.
"""
from __future__ import annotations

import json
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import evidence, ledger, org, outputs, procs, projects, render, roles
from .ground import BENCH, BENCH_ZH, CURRENCY, MARKET_ZH, Ground, market_of
from .privacy import redact
from .providers import ProviderError, registry
from .roles import ROLES, RULES, brief, outputs_block, schema, sources_block
from .store import STAGES, Run, now

SPECIALISTS = ["equity", "quant", "macro", "risk"]


class Blocked(Exception):
    def __init__(self, positions: list[dict]):
        self.positions = positions
        super().__init__("岗位不可用")


class Paused(Exception):
    """Gated mode: a stage is done and waits for /advance. The run worker is released meanwhile."""


def stop_run(run: Run) -> None:
    with run.lock:
        if run.state()["status"] == "stopped":
            return
        run.set(cancel=True, status="stopped")
        procs.stop(run.id)
        ledger.close_active(run, "stopped")
        run.event("system", "stopped", "已被你停止")


def block_run(run: Run, positions: list[dict]) -> None:
    with run.lock:
        if run.state().get("cancel"):
            return
        blocked = {"roles": positions, "t": now()}
        run.set(status="blocked", blocked=blocked)
        ledger.close_active(run, "failed", pipeline_only=True)
        run.event("system", "blocked", "有岗位没有可用的模型：在组织页安排或更换后继续", blocked=blocked)


def next_round(run: Run) -> int:
    """The next free round number. Manual revisions (room.revise) and objection re-verification (reverify) share the
    ~resp / ~ruling / ~revision names, and a saved role output is reused, so a shared round would hand one operation
    the other's old decision."""
    used = [int(n) for p in (run.dir / "roles").glob("*.json")
            for n in re.findall(r"~(?:revision|ruling|resp)(\d+)$", p.stem)]
    return 1 + max(used, default=0)


def sids(groups) -> list[str]:
    """All S# ids in a list of source lists (tolerates "S1, S4" written as one entry), in order."""
    found = {m for g in groups for s in (g or []) for m in re.findall(r"S\d+", str(s))}
    return sorted(found, key=lambda x: int(x[1:]))


def _strip_ext_marks(v):
    """The web researcher numbers its own sources [S13]; drop them so they don't clash with the desk's S#."""
    if not isinstance(v, str):
        return v
    return re.sub(r"\s*\[S\d+(?:\s*[,，]\s*S\d+)*\]\s*", "", v).strip()


def missing_setup(setup: dict) -> list[str]:
    """Assumptions the Equity specialist must give as numbers before the valuation tools can run."""
    miss = []
    m = setup.get("method")
    if m == "residual_income":
        ri = setup.get("ri") or {}
        miss += [f"ri.{k}" for k in ("g", "years", "payout") if ri.get(k) is None]
        ke = ri.get("ke") or {}
        if ke.get("method") not in ("peer_implied", "capm", "given"):
            miss.append("ri.ke.method")
        elif ke["method"] == "capm":
            miss += [f"ri.ke.{k}" for k in ("rf", "erp") if ke.get(k) is None]
        elif ke["method"] == "given" and ke.get("value") is None:
            miss.append("ri.ke.value")
        cases = ri.get("cases") or []
        if len(cases) < 2:
            miss.append("ri.cases（至少熊/基准/牛）")
        for c in cases:
            miss += [f"{c.get('name', '?')}.{k}" for k in ("roe_start", "roe_end", "probability") if c.get(k) is None]
        probs = [c.get("probability") for c in cases]
        if cases and all(isinstance(p, (int, float)) for p in probs) and abs(sum(probs) - 1) > 0.011:
            miss.append("情景概率之和应为 1")
    elif m == "fcf_dcf":
        if not (setup.get("dcf") or {}).get("stages"):
            miss.append("dcf.stages")
        sc = setup.get("scenarios") or []
        if len(sc) < 2:
            miss.append("scenarios（至少熊/基准/牛）")
        for c in sc:
            miss += [f"{c.get('name', '?')}.{k}" for k in ("stages", "probability") if not c.get(k)]
        probs = [c.get("probability") for c in sc]
        if sc and all(isinstance(p, (int, float)) for p in probs) and abs(sum(probs) - 1) > 0.011:
            miss.append("情景概率之和应为 1")
    return miss


class Pipeline:
    def __init__(self, run: Run, owner: str | None = None):
        self.run = run
        self.owner = owner or run.id

    # ------------------------------------------------------------------------------------------
    @property
    def spec(self) -> dict:
        return self.run.state()["spec"]

    def check_cancel(self):
        procs.check(self.owner)
        if self.owner == self.run.id and self.run.state().get("cancel"):
            raise procs.Stopped("已被你停止")

    def call(self, role_id: str, schema_key: str, task: str, context: str, *,
             brief_key: str | None = None, save: bool = True, expect=None) -> dict:
        """expect: the objection ids a response or a ruling must cover (outputs.check asks again for the missing)."""
        base = re.split(r"[#~]", role_id)[0]
        self.check_cancel()
        if save and (prev := self.run.role_output(role_id)) is not None:
            return prev
        zh = ROLES[base][0]
        project = projects.get(self.run.state()["project"])
        holder, backups, _ = org.assignment(base, project)
        effort = org.effort(base)
        prompt = "\n\n".join(x for x in [
            roles.header(base, self.spec), RULES, brief(brief_key or base), f"本轮任务：\n{task}", context,
            f"输出格式（只输出这个 JSON 对象）：\n{schema(schema_key)}"] if x)
        with self.run.lock:
            self.check_cancel()
            row = ledger.new_task(self.run, role_id, task)
            self.run.roster(role_id, role=base, name=zh, task=row["id"], status="queued")
        tid = row["id"]
        reasons = []
        bad_output = False
        for name in [holder, *backups]:
            self.check_cancel()
            p = registry().get(name) if name else None
            with procs.owned(self.owner):
                ok, why = p.available() if p else (False, "未配置此来源" if name else org.NOT_SET)
            if not ok:
                reasons.append(f"{name}：{why}" if name else why)
                continue
            started = now()
            with self.run.lock:
                self.check_cancel()
                self.run.roster(role_id, provider=name, model=p.label, vendor=p.vendor, family=p.family,
                                status="working", started=started, error=None)
                ledger.update_task(self.run, tid, holder=name, model=p.label, vendor=p.vendor, status="working",
                                   started=started)
                self.run.event(role_id, "working", f"{zh} 开始工作（{p.label}）")
            t0 = time.monotonic()
            try:
                answer = p.complete(prompt, workdir=self.run.dir, owner=self.owner, effort=effort)
                self.check_cancel()
                data, res = outputs.parse(schema_key, answer, expect=expect)
                if res.fatal or res.retry:
                    self.run.event(role_id, "note", f"{zh} 的输出不符合格式（{outputs.summary(res.fatal + res.retry)}），要求修正")
                    try:
                        again = p.complete(outputs.repair_prompt(schema_key, res, answer), workdir=self.run.dir,
                                           owner=self.owner, effort=effort)
                    except ProviderError:
                        if res.fatal:
                            raise
                        again = None  # the first answer was usable: keep it rather than lose it
                    self.check_cancel()
                    fixed, res2 = outputs.parse(schema_key, again, final=True, expect=expect) if again else (None, None)
                    if res2 is not None and not res2.fatal:
                        data, res, answer = fixed, res2, again
                    elif not res.fatal:
                        data, res = outputs.parse(schema_key, answer, final=True, expect=expect)
                    else:
                        raise ValueError(outputs.summary((res2 or res).fatal))
            except ProviderError as e:
                self.check_cancel()
                reasons.append(f"{name}：{redact(str(e))} {p.how_to_enable}")
                self.run.event(role_id, "note", reasons[-1])
                continue
            except ValueError as e:
                # Twice unusable (not JSON, or missing what the desk needs): the same-vendor backup gets its turn
                # before the run fails.
                bad_output = True
                reasons.append(f"{name}：两次输出都不可用（{e}）")
                self.run.event(role_id, "note", reasons[-1])
                continue
            with self.run.lock:
                self.check_cancel()
                secs = round(time.monotonic() - t0)
                meta = dict(provider=name, model=p.label, family=p.family, vendor=p.vendor, seconds=secs, task=tid)
                if res.fixes:
                    meta["format_fixes"] = res.fixes[:40]
                    self.run.event(role_id, "note", f"{zh} 的输出有 {len(res.fixes)} 处格式问题已处理：{outputs.summary(res.fixes)}")
                data["_meta"] = meta
                self.run.call_log(role_id, prompt, answer, p.label, secs)
                added = []
                if save:
                    added = self.run.add_claims(role_id, row["stage"], data.get("claims") or [])
                fields = ledger.result_fields(data, added)
                ledger.update_task(self.run, tid, **fields, status="done", finished=now(), seconds=secs)
                self.run.roster(role_id, status="done", seconds=secs, finished=now(), claims=len(added))
                if save:
                    self.run.save_role_output(role_id, data)
                self.run.event(role_id, "post", data.get("one_liner") or f"{zh} 完成",
                               body=fields["result_md"][:6000], claims=fields["claims"], seconds=secs)
            return data
        reason = "；".join(reasons)
        with self.run.lock:
            self.check_cancel()
            self.run.roster(role_id, status="failed", error=reason)
            ledger.update_task(self.run, tid, status="failed", finished=now(), error=reason)
        if bad_output:  # a model answered but not usably: the run fails (resume retries) rather than wait for a holder
            raise ValueError("模型输出不符合格式：" + reason)
        raise Blocked([dict(role=base, provider=holder, reason=reason)])

    def gate(self, stage: str):
        """Gated mode stops the run here instead of waiting in the worker, which would hold the only run slot
        (max_parallel_runs) until you approve. POST /advance queues the run again, and the finished stages and saved
        role outputs are skipped, so it carries on with the next stage."""
        with self.run.lock:
            self.check_cancel()
            self.run.stage_status(stage, "done")
            state = self.run.state()
            if state.get("mode") != "gated" or stage == "verify" or state.get("advance") == stage:
                return
            self.run.set(status="paused", waiting_after=stage)
            self.run.event("system", "gate", f"{stage} 阶段完成，等待确认后继续（可以先修改规格卡或提出异议）", stage=stage)
        raise Paused()

    # ------------------------------------------------------------------------------------------
    def execute(self):
        import os
        try:
            with self.run.lock:
                self.check_cancel()
                state = self.run.state()
                done = [s for s in STAGES if state["stages"][s]["status"] == "done"]
                if state.get("mode") == "gated" and done and done[-1] != "verify" and state.get("advance") != done[-1]:
                    # Stopped or interrupted while waiting at a gate: wait there again rather than skip your approval.
                    self.run.set(status="paused", waiting_after=done[-1], error=None, blocked=None)
                    self.run.event("system", "gate", f"{done[-1]} 阶段完成，等待确认后继续（可以先修改规格卡或提出异议）",
                                   stage=done[-1])
                    return
                self.run.set(status="running", error=None, blocked=None, waiting_after=None, pid=os.getpid(),
                             started=state.get("started") or now())
            blocked = org.preflight(self.run)
            if blocked:
                raise Blocked(blocked)
            for stage in STAGES:
                if self.run.state()["stages"][stage]["status"] == "done":
                    continue
                self.check_cancel()
                self.run.stage_status(stage, "running")
                getattr(self, f"stage_{stage}")()
                self.gate(stage)
            with self.run.lock:
                self.check_cancel()
                self.run.set(status="done", stage="verify", finished=now())
                self.run.event("system", "done", "研究完成，报告停在初稿：还有阻断异议没有裁决"
                               if self.run.state().get("report_hold") else "研究完成，报告已定稿")
        except Paused:
            return
        except procs.Stopped:
            if not self.run.state().get("cancel"):
                stop_run(self.run)
        except Blocked as e:
            block_run(self.run, e.positions)
        except Exception as e:  # noqa: BLE001
            if self.run.state().get("cancel"):
                return
            ledger.close_active(self.run, "failed", pipeline_only=True)
            tb = redact(traceback.format_exc())
            (self.run.dir / "error.txt").write_text(tb, encoding="utf-8")
            stage = self.run.state().get("stage")
            if stage:
                self.run.update(lambda s: s["stages"][stage].update(status="failed"))
            self.run.update(lambda s, msg=f"{type(e).__name__}: {e}": s.update(status="failed", error=redact(msg)))
            self.run.event("system", "error", f"运行失败：{type(e).__name__}: {e}")

    # ---- Frame ------------------------------------------------------------------------------
    def stage_frame(self):
        spec = self.spec
        sym = spec["symbol"]
        mkt = market_of(sym)
        self.run.update(lambda s: s["spec"].update(market=mkt, market_zh=MARKET_ZH[mkt], currency=CURRENCY[mkt],
                                                   benchmark=BENCH[mkt], benchmark_zh=BENCH_ZH[BENCH[mkt]],
                                                   date=s["spec"].get("date") or date.today().isoformat()))
        g = Ground(self.run)
        sid = g.step("公司概况（ta_data.py profile）", lambda: g.simple(
            "profile", ["ta_data.py", "profile", sym], "公司概况、估值倍数与分析师目标价", "Yahoo Finance，ta_data.py profile"))
        if not sid:
            raise RuntimeError(f"no Yahoo profile for {sym}: check the symbol")
        d = self.call("director", "director",
                      "读公司概况，为这次研究立题：确定同业、估值方法、要回答的问题、需要上网查的事实。用户已经在规格卡里给出的"
                      "字段（同业、无风险利率等）保持不变。",
                      sources_block(self.run, [sid]) + "\n\n规格卡（用户给的）：\n" + json.dumps(spec, ensure_ascii=False, indent=1))

        def merge(s):
            sp = s["spec"]
            for k in ("name", "name_en", "sector", "industry", "is_financial", "valuation_method", "method_reason",
                      "key_questions", "success_criteria", "web_queries"):
                if d.get(k) not in (None, "", []) and not sp.get(k):
                    sp[k] = d[k]
            if not sp.get("peers"):
                sp["peers"] = [p for p in d.get("peers", []) if p and p.upper() != sym.upper()][:8]
        self.run.update(merge)
        self.run.event("director", "spec", "规格卡已生成", spec=self.spec)

    # ---- Ground -----------------------------------------------------------------------------
    def stage_ground(self):
        spec = self.spec
        g = Ground(self.run)
        queries = list(spec.get("web_queries") or [])
        if spec.get("rf") not in (None, ""):
            queries = [q for q in queries if q.get("id") != "rf"]
        if queries:
            try:
                w = self.call("web_researcher", "web_researcher",
                              "逐条检索下面的问题，只返回能用链接和日期证实的事实：\n" + json.dumps(queries, ensure_ascii=False, indent=1),
                              f"今天是 {spec['date']}。标的 {spec.get('name')} {spec['symbol']}（{spec.get('market_zh')}，"
                              f"交易币种 {spec.get('currency')}）。")
                for f in w.get("facts", []):
                    f = {k: _strip_ext_marks(v) for k, v in f.items()}
                    text = (f"问题：{f.get('question')}\n答案：{f.get('answer')}\n数值：{f.get('value')} {f.get('unit', '')}\n"
                            f"日期：{f.get('as_of')}\n来源：{f.get('publisher', '')}《{f.get('source_title', '')}》 {f.get('url', '')}\n"
                            f"原文：{f.get('quote', '')}\n（网络研究员检索转述）")
                    sid = self.run.add_source(f"{f.get('publisher', '')}：{f.get('source_title') or f.get('question')}",
                                              f"网络报道（{w['_meta']['model']} 检索）", f.get("as_of") or spec["date"], kind="网络",
                                              url=f.get("url"), text=text)
                    if f.get("id") == "rf" and spec.get("rf") in (None, "") and isinstance(f.get("value"), (int, float)):
                        v = float(f["value"])
                        v = v * 100 if v < 0.2 else v
                        self.run.update(lambda s, v=v, sid=sid: s["spec"].update(rf=round(v, 4), rf_source=sid))
                        self.run.event("web_researcher", "note", f"无风险利率取 {v:.2f}%[{sid}]")
            except ProviderError as e:
                self.run.warn(f"网络检索不可用：{e}")
        g.step("数据包 ta_data.py bundle（行情、指标、基本面、新闻、情绪）", g.bundle)
        self._trim_market(g)
        g.step("年度三表", g.statements)
        g.step("跨市场概览", g.markets)
        g.step("定期报告清单", g.filings)
        g.step("收益与风险", g.risk)
        g.step("技术指标", g.indicators)
        g.step("价格序列（图表用）", g.prices)
        g.step("DCF 输入与 WACC", g.inputs)
        peers = self.spec.get("peers") or []
        res = g.step("同业指标", lambda: g.peers(peers))
        if res and res[1]:
            self.run.update(lambda s: s.update(peers_json=str(res[1])))
        self.run.event("ground", "note", f"取证完成：{len(self.run.sources())} 份来源")

    def _trim_market(self, g: Ground):
        """market.md carries a year of daily OHLCV; keep the last 40 rows so the snapshot fits a prompt."""
        f = g.gdir / "market.md"
        if not f.exists():
            return
        t = f.read_text(encoding="utf-8")
        (g.gdir / "market_full.md").write_text(t, encoding="utf-8")
        m = re.search(r"(## stock_data\n)(.*?)(\n## )", t, flags=re.S)
        if m:
            rows = m.group(2).strip().splitlines()
            head = [r for r in rows[:12] if not re.match(r"^\s*\d{4}-\d{2}-\d{2}", r)]
            body = [r for r in rows if re.match(r"^\s*\d{4}-\d{2}-\d{2}", r)]
            if len(body) > 40:
                keep = "\n".join(head + [f"…（省略 {len(body) - 40} 行，完整数据见 market_full.md）"] + body[-40:])
                f.write_text(t[:m.start(2)] + keep + t[m.end(2):], encoding="utf-8")

    # ---- Ideas ------------------------------------------------------------------------------
    def ids(self, *names) -> list[str]:
        """The latest source of each named tool output (a re-run with other output is saved as name-2.md, …), and
        every web fact when "web" is named."""
        latest: dict[str, str] = {}
        web = []
        for s in self.run.sources():  # in the order they were added, so the last match is the newest
            m = re.search(r"/([^/]+?)(?:-\d+)?\.md$", s.get("file", ""))
            if m and m[1] in names:
                latest[m[1]] = s["id"]
            elif "web" in names and s["kind"] == "网络":
                web.append(s["id"])
        return list(latest.values()) + web

    def stage_ideas(self):
        spec = self.spec
        g = Ground(self.run)
        setup_ctx = sources_block(self.run, self.ids("profile", "fundamentals", "statement_income", "statement_balance",
                                                       "statement_cashflow", "valuation_inputs", "peers", "web", "market"),
                                  cap=14000)
        setup = self.call("equity#setup", "equity_setup",
                          f"先定估值设定（研究总监建议的方法：{spec.get('valuation_method')}，理由：{spec.get('method_reason')}）。"
                          "银行和保险的自由现金流包含存贷款或保险资金流动，不用 FCF 型 DCF，用剩余收益模型（residual_income）。"
                          "其他公司用 fcf_dcf，并给出熊/基准/牛三个情景。数据类输入要有来源；假设类输入由你给出数值并说明依据。",
                          setup_ctx, brief_key="equity_setup")
        miss = missing_setup(setup)
        if miss:
            self.run.event("equity", "note", "估值设定缺少必须由分析师给出的假设：" + "、".join(miss) + "，退回补齐")
            setup = self.call("equity#setup-fix", "equity_setup",
                              "你上一版估值设定缺少这些必须给出数值的假设：" + "、".join(miss) + "。假设不是事实数据，"
                              "由你以资料为锚给出数值并标 [推断]、写依据。其余内容保持不变，输出完整的估值设定。\n\n上一版：\n"
                              + json.dumps({k: v for k, v in setup.items() if k != "_meta"}, ensure_ascii=False),
                              setup_ctx, brief_key="equity_setup")
            if (still := missing_setup(setup)):
                self.run.warn("估值设定仍缺少：" + "、".join(still))
        method = setup.get("method") or spec.get("valuation_method") or "fcf_dcf"
        peers = setup.get("peers") or spec.get("peers") or []
        if peers != spec.get("peers"):
            res = g.step("同业指标（按估值设定）", lambda: g.peers(peers))
            if res and res[1]:
                self.run.update(lambda s: s.update(peers_json=str(res[1])))
        g.step("可比公司估值", lambda: g.comps(peers))
        if method == "residual_income" and setup.get("ri"):
            pj = self.run.state().get("peers_json")
            from pathlib import Path
            g.step("剩余收益模型", lambda: g.residual_income(setup, Path(pj) if pj else None))
        elif method == "fcf_dcf":
            if self.ids("valuation_inputs"):
                g.step("DCF", lambda: g.dcf(setup))
                g.step("反向 DCF", lambda: g.reverse(setup))
                g.step("情景估值", lambda: g.scenarios(setup))
        self.run.update(lambda s: s["spec"].update(valuation_method=method))

        val_ids = self.ids("valuation_inputs", "valuation_dcf", "valuation_reverse", "valuation_scenarios",
                           "valuation_comps", "valuation_ri", "peers")
        ctx = {
            "equity": sources_block(self.run, self.ids("profile", "fundamentals", "statement_income", "statement_balance",
                                                        "statement_cashflow", "news", "web", "filings") + val_ids, cap=14000),
            "quant": sources_block(self.run, self.ids("market", "indicators", "risk", "social", "profile"), cap=20000),
            "macro": sources_block(self.run, self.ids("markets", "news", "web", "profile"), cap=20000),
            "risk": sources_block(self.run, self.ids("fundamentals", "statement_balance", "risk", "market", "news", "web",
                                                      "profile") + val_ids, cap=12000),
        }
        tasks = {
            "equity": "写股票研究报告：业务、业绩（看三表和新闻）、资产质量或竞争力、估值（用上面估值工具的输出，不要自己另算一套）。"
                      "给出 valuation_rows（估值区间图的每一行）、公允价值区间、封面候选指标，以及估值明细章节 valuation_md。"
                      "估值设定：" + json.dumps({k: setup.get(k) for k in ("method", "reason", "dcf", "scenarios", "ri")},
                                              ensure_ascii=False),
            "quant": "写量化研究报告：收益与风险（对基准）、趋势动量和关键价位（用核验快照和指标）、情绪与资金。给出 levels 和 sentiment。",
            "macro": "写宏观背景报告：只写与这家公司有关的利率、流动性、政策、市场风格，以及它们怎样传导到这家公司。",
            "risk": "写风险分析报告：价格风险、资产负债表风险、事件与政策风险，每个风险写机制、量级、早期信号，并给 risk_table。",
        }
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {r: ex.submit(self.call, r, r, tasks[r], ctx[r]) for r in SPECIALISTS}
            blocked = []
            for future in futs.values():
                try:
                    future.result()
                except Blocked as exc:
                    blocked.extend(exc.positions)
            if blocked:
                raise Blocked(blocked)

    # ---- Plan -------------------------------------------------------------------------------
    def stage_plan(self):
        spec = self.spec
        rounds = int(spec.get("debate_rounds") or 2)
        base_ctx = sources_block(self.run, [], full=False) + "\n\n四位专家的报告：\n" + outputs_block(self.run, SPECIALISTS)
        turns: list[str] = []
        for i in range(1, rounds + 1):
            for side in ("bull", "bear"):
                rid = f"{side}#{i}"
                label = "开场" if (i == 1 and side == "bull") else "回应" if i == 1 else "答辩"
                other = "空方" if side == "bull" else "多方"
                task = (f"第 {i} 轮，{label}。" + ("先给出最有力的看多论据。" if rid == "bull#1" else
                                                  f"逐条回应{other}上一轮的具体论点（引用其 claim id），再补充你的论据。"))
                self.call(rid, "debate", task, base_ctx + ("\n\n辩论记录：\n" + outputs_block(self.run, turns) if turns else ""),
                          brief_key=side)
                turns.append(rid)
        self.run.update(lambda s: s.update(debate_turns=turns))
        self.call("research_manager", "research_manager",
                  "裁决这场辩论：按证据的分量而不是发言顺序判断；分歧本身不是给持有评级的理由。给出评级、理由、策略和多空论点对照表。",
                  base_ctx + "\n\n辩论记录：\n" + outputs_block(self.run, turns))
        tr_ctx = (sources_block(self.run, self.ids("market", "web"), cap=12000) + "\n\n" +
                  outputs_block(self.run, ["research_manager", "quant", "equity"]))
        self.call("trader", "trader", "把研究经理的计划变成可执行的交易方案：操作、分批入场价、止损、复核节点、仓位举例。", tr_ctx)

    # ---- Build ------------------------------------------------------------------------------
    def stage_build(self):
        spec = self.spec
        rounds = int(spec.get("risk_rounds") or 2)
        ctx = sources_block(self.run, [], full=False) + "\n\n" + outputs_block(self.run, ["trader", "research_manager", "risk",
                                                                                         "quant", "equity"])
        turns: list[str] = []
        for i in range(1, rounds + 1):
            for side in ("aggressive", "conservative"):
                rid = f"{side}#{i}"
                self.call(rid, "riskturn", ("提出你的方案。" if i == 1 else "答辩：逐条回应对方。") + "针对交易员方案的仓位、分批、止损。",
                          ctx + ("\n\n风控辩论记录：\n" + outputs_block(self.run, turns) if turns else ""), brief_key=side)
                turns.append(rid)
        self.call("neutral", "neutral", "权衡激进和保守两方，指出各自说对的地方，提出调整后的方案，并给三方方案对照表。",
                  ctx + "\n\n风控辩论记录：\n" + outputs_block(self.run, turns))
        turns.append("neutral")
        self.run.update(lambda s: s.update(risk_turns=turns))
        th_ctx = (sources_block(self.run, self.ids("profile", "fundamentals", "valuation_reverse", "valuation_ri",
                                                    "valuation_scenarios"), cap=10000)
                  + "\n\n" + outputs_block(self.run, ["research_manager", "trader", "equity", "risk", "neutral"]))
        self.call("thesis", "thesis", "论点检验：一致预期与我们看法的差异（评级、目标价、现价隐含），事前验尸（一年后亏损三分之一最可能的原因"
                                      "和早期信号），并给出评级触发指标。", th_ctx)
        self.decide()
        render.build(self.run, self.owner, final=False)
        self.run.event("system", "report", "报告初稿已生成", files=self.report_files())

    def decide(self, revision: str = "", round_tag: str = "1"):
        spec = self.spec
        others = ["research_manager", "trader", *self.run.state().get("risk_turns", []), "thesis"]
        ctx = (sources_block(self.run, [], full=False) + "\n\n" + outputs_block(self.run, others + SPECIALISTS)
               + "\n\n股票研究的估值行与封面候选指标：\n" + json.dumps(
                   {k: (self.run.role_output("equity") or {}).get(k) for k in ("valuation_rows", "fair_value", "kpis")},
                   ensure_ascii=False))
        task = ("做最终决策：评级、执行摘要、投资论点、评级变化条件；采纳哪一个风控方案；最终交易方案；封面内容；决策链八步各一句话。"
                f"期限 {spec.get('horizon', '6–12 个月')}。")
        if revision:
            task = "这是根据核验意见的修订版。" + revision + "\n\n" + task
            old = self.run.role_output("portfolio_manager") or {}
            ctx += "\n\n上一版决策：\n" + json.dumps({k: old.get(k) for k in ("rating", "executive_summary_md", "thesis_md",
                                                                               "final_plan")}, ensure_ascii=False)
        role_id = f"portfolio_manager~revision{round_tag}" if revision else "portfolio_manager"
        output = self.call(role_id, "portfolio_manager", task, ctx)
        with self.run.lock:
            self.check_cancel()
            if revision:
                if not self.run.role_output("portfolio_manager_v1"):
                    self.run.save_role_output("portfolio_manager_v1", old)
                claims = self.run.claims()
                for c in claims:
                    if c["role"].split("~")[0] == "portfolio_manager" and c["role"] != role_id and c["status"] != "revised":
                        c["status"] = "superseded"
                self.run.save_claims(claims)
                self.run.save_role_output("portfolio_manager", output)
            ref = output.get("_meta", {}).get("task") or role_id
            ledger.decision(self.run, "revision" if revision else "final", "组合经理",
                            output.get("one_liner") or output.get("rating") or "已确定评级",
                            "verify" if revision else "build", [ref])

    def report_files(self) -> dict:
        r = self.run.state().get("report") or {}
        return {k: r.get(k) for k in ("html", "pdf")}

    # ---- Verify -----------------------------------------------------------------------------
    def stage_verify(self):
        stats = evidence.check_claims(self.run)
        cov = self._coverage()
        self.run.update(lambda s: s.update(checks=stats, coverage=cov))
        self.run.event("system", "checks", f"机器核对：数字 {stats['numbers_found']}/{stats['numbers']} 在来源中找到，"
                                           f"算式 {stats['calcs_ok']}/{stats['calcs']} 复算一致；正文数字标注率 {cov['share']:.0%}",
                       stats=stats, coverage=cov)
        ledger = self._ledger_text()
        decisive = [c for c in self.run.claims() if c["importance"] == "决定性" or any(not k["ok"] for k in c["checks"])]
        src_ids = sids(c.get("sources", []) for c in decisive)
        rv_ctx = sources_block(self.run, src_ids[:10], cap=8000) + "\n\n结论台账（含机器检查结果）：\n" + ledger
        ch_ctx = (sources_block(self.run, [], full=False) + "\n\n" +
                  outputs_block(self.run, ["portfolio_manager", "research_manager", "thesis", "equity", "risk",
                                           *self.run.state().get("debate_turns", [])]) + "\n\n结论台账：\n" + ledger)
        with ThreadPoolExecutor(max_workers=2) as ex:
            fr = ex.submit(self.call, "reviewer", "reviewer",
                           "独立复核这份研究：逐条看决定性和重要的结论，以及机器检查没通过的数字；对错误、无来源、逻辑问题提出异议。"
                           "只针对真实问题，不为了提而提。", rv_ctx)
            fc = ex.submit(self.call, "challenger", "challenger",
                           "站在反方，提出最可能推翻最终评级或交易方案的 2–5 条异议，每条挂到具体的 claim id 上。", ch_ctx)
            rv, chl = fr.result(), fc.result()
        self._file_objections("reviewer", rv)
        self._file_objections("challenger", chl)
        for v in rv.get("verdicts", []):
            self._set_claim(v.get("claim_id"), verdict=v.get("verdict"), verdict_note=v.get("note"))
        self.resolve_objections()
        self.prepare_final()  # again: a revised decision brings new claims and maybe another author
        held = publish(self.run, self.owner)
        self._result()
        self.finish_reviews()
        self.run.event("system", "report", held_text(held) if held else "报告已定稿", files=self.report_files())

    def resolve_objections(self, round_tag: str = "1"):
        """Owners answer open objections, the reviewer rules, the PM revises if a ruling requires it."""
        claims = self.run.claims()
        open_obj = [(c, o) for c in claims for o in c["objections"]
                    if o["status"] == "open" and (o["severity"] in ("致命", "重要") or o["by"] == "用户" or o.get("level") == "blocking")]
        saved_ruling = self.run.role_output(f"reviewer~ruling{round_tag}")
        if not open_obj and not saved_ruling and not any(o.get("status") == "answered" for c in claims for o in c["objections"]):
            self.run.event("system", "note", "没有需要回应的异议")
            return
        by_owner: dict[str, list] = {}
        for c, o in open_obj:
            by_owner.setdefault(c["role"], []).append((c, o))
        for owner, items in by_owner.items():
            base = re.split(r"[#~]", owner)[0]
            if base not in ROLES:
                continue
            text = "\n\n".join(f"异议 {o['id']}（{o['by']}，{o['severity']}，{o.get('kind', '')}）针对 {c['id']}：{c['text']}\n"
                               f"异议内容：{o['text']}" for c, o in items)
            src_ids = sids(c.get("sources", []) for c, _ in items)
            r = self.call(f"{owner}~resp{round_tag}", "response",
                          "回应针对你的结论的异议：对的就接受并给出修订后的结论，不对就用证据反驳。",
                          sources_block(self.run, src_ids[:8], cap=8000) + "\n\n" + text,
                          brief_key=base, expect=[o["id"] for _, o in items])
            for resp in r.get("responses", []):
                self._set_objection(resp.get("objection_id"), response=resp.get("text"), stance=resp.get("stance"),
                                    revised_claim=resp.get("revised_claim"), status="answered")
        # An objection its author skipped still goes to the ruling, so it cannot slip past Verify unanswered.
        still_open = {o["id"] for c in self.run.claims() for o in c["objections"] if o["status"] == "open"}
        for _, o in open_obj:
            if o["id"] in still_open:
                self._set_objection(o["id"], response="（作者没有回应这条异议）", stance="未回应", status="answered")
        claims = self.run.claims()
        answered = [(c, o) for c in claims for o in c["objections"] if o["status"] == "answered"]
        if not answered and not saved_ruling:
            return
        text = "\n\n".join(f"{o['id']} 针对 {c['id']}（{c['text']}）\n异议（{o['by']}）：{o['text']}\n"
                           f"回应（{o.get('stance')}）：{o.get('response')}" for c, o in answered)
        ru = saved_ruling or self.call(f"reviewer~ruling{round_tag}", "ruling",
                       "对每一条异议和回应做裁决：异议成立还是驳回；并判断最终决策是否需要修订。",
                       "最终决策摘要：\n" + outputs_block(self.run, ["portfolio_manager"]) + "\n\n异议与回应：\n" + text,
                       brief_key="reviewer", expect=[o["id"] for _, o in answered])
        ledger.decision(self.run, "ruling", "复核员", ru.get("one_liner") or ru.get("impact_note") or "已完成裁决",
                        "verify", [ru.get("_meta", {}).get("task") or f"reviewer~ruling{round_tag}"])
        for x in ru.get("rulings", []):
            self._set_objection(x.get("objection_id"), ruling=x.get("ruling"), ruling_note=x.get("note"), status="ruled", ruled_at=now())
        unruled = blocking_open(self.run)
        if unruled:
            self.run.warn("复核员没有裁决这些阻断异议，报告会停在初稿，请在结论页裁决：" + "、".join(unruled))
        settle_claims(self.run)
        if ru.get("decision_impact") == "需修订":
            self.run.event("system", "note", "裁决要求修订最终决策，组合经理重写")
            self.decide(revision=ru.get("impact_note") or "按裁决修订", round_tag=round_tag)

    def _file_objections(self, who: str, out: dict):
        zh = ROLES[who][0]
        ids = {c["id"] for c in self.run.claims()}
        for o in out.get("objections", []):
            cid, text = o.get("claim_id"), str(o.get("text", ""))
            if cid not in ids:
                # Kept on the final decision rather than lost, and labelled, so nobody reads it as aimed at that claim.
                if cid:
                    text = f"（原指向不存在的结论 {cid}）{text}"
                cid = next((c["id"] for c in self.run.claims() if c["role"] == "portfolio_manager"), None)
            if cid and not any(text == prev["text"] and prev["by"] == zh
                               for c in self.run.claims() if c["id"] == cid for prev in c["objections"]):
                self.run.add_objection(cid, zh, text, o.get("severity", "重要"), o.get("kind", ""),
                                       vendor=out.get("_meta", {}).get("vendor"), task=out.get("_meta", {}).get("task"))
        self.run.event(who, "objections", f"{zh} 提出 {len(out.get('objections', []))} 条异议")

    def _set_claim(self, cid, **kw):
        with self.run.lock:
            claims = self.run.claims()
            for c in claims:
                if c["id"] == cid:
                    c.update({k: v for k, v in kw.items() if v is not None})
            self.run.save_claims(claims)

    def _set_objection(self, oid, **kw):
        with self.run.lock:
            claims = self.run.claims()
            for c in claims:
                for o in c["objections"]:
                    if o["id"] == oid:
                        o.update({k: v for k, v in kw.items() if v is not None})
            self.run.save_claims(claims)

    def _ledger_text(self) -> str:
        out = []
        for c in self.run.claims():
            if c["status"] == "superseded":
                continue
            chk = "；".join(("✓" if k["ok"] else "✗") + k["detail"] for k in c["checks"])
            nums = "，".join(f"{n.get('label')}={n.get('value')}{n.get('unit', '')}[{n.get('source')}]" for n in c["numbers"])
            out.append(f"- {c['id']}（{ROLES.get(c['role'].split('#')[0], (c['role'],))[0]}，{c['tag']}，{c['importance']}）{c['text']}"
                       + (f"\n  数字：{nums}" if nums else "") + (f"\n  算式：{c['calc']} = {c.get('result')}" if c["calc"] else "")
                       + (f"\n  机器检查：{chk}" if chk else ""))
        return "\n".join(out)

    def _coverage(self) -> dict:
        text = []
        for p in self.run.dir.glob("roles/*.json"):
            o = json.loads(p.read_text(encoding="utf-8"))
            text += [str(v) for k, v in o.items() if k.endswith("_md") and isinstance(v, str)]
        return evidence.marker_coverage("\n".join(text))

    def prepare_final(self):
        """What a final report states about its checks and its independence, recomputed for the version about to be
        published. The first Verify, re-verification and manual revisions all render through here."""
        stats = evidence.check_claims(self.run)
        self.run.update(lambda s: s.update(checks=stats, coverage=self._coverage()))
        self._independence()

    def _independence(self):
        tasks = [t for t in ledger.read(self.run)["tasks"] if t["kind"] == "pipeline" and t["status"] == "done"]
        # Authors are the analysis positions, including their answers to objections and the decision revisions
        # written during Verify. The report calls the review independent only if the reviewer AND the challenger
        # come from other vendors.
        authors = {t["vendor"] for t in tasks if ROLES.get(t["owner"], ("", "", ""))[2] in ("ideas", "plan", "build")}
        checkers = {t["vendor"] for t in tasks if t["owner"] in ("reviewer", "challenger")}
        independent = bool(authors and checkers and not authors & checkers)
        self.run.set(independent_review=independent, author_vendors=sorted(authors),
                     author_families=sorted({"claude": "anthropic", "gpt": "openai"}.get(v, v) for v in authors))
        if authors & checkers:
            self.run.warn("作者与复核员或挑战者使用了同一家厂商的模型，复核独立性受限。")

    def finish_reviews(self):
        ledger.review(self.run)

    def _result(self):
        pm = self.run.role_output("portfolio_manager") or {}
        tr = pm.get("final_plan") or {}
        claims = self.run.claims()
        objs = [o for c in claims for o in c["objections"]]
        self.run.update(lambda s: s.update(result={
            "rating": pm.get("rating"), "rating_en": roles.RATINGS.get(pm.get("rating", ""), ""),
            "horizon": pm.get("horizon"), "fair_value": pm.get("fair_value"), "plan": tr,
            "one_liner": pm.get("one_liner"),
            "objections": {"total": len(objs), "upheld": sum(o.get("ruling") == "成立" for o in objs),
                           "dismissed": sum(o.get("ruling") == "驳回" for o in objs)},
            "independent_review": s.get("independent_review")}))


def run_pipeline(run_id: str):
    with procs.owned(run_id):
        Pipeline(Run(run_id)).execute()


def blocking_open(run: Run) -> list[str]:
    """Blocking objections nobody has ruled on: still open, or answered but not ruled. Same count as the UI's."""
    return [f.get("fid") or f["id"] for f in ledger.findings(run)["findings"]
            if f["level"] == "blocking" and f["status"] in ("open", "answered")]


def held_text(held: list[str]) -> str:
    names = "、".join(held[:6]) + ("…" if len(held) > 6 else "")
    return (f"报告停在初稿：{len(held)} 条阻断异议没有裁决（{names}）。在结论页逐条裁决后点「定稿」，"
            "或点「重新复核」让复核员裁决")


def publish(run: Run, owner: str) -> list[str]:
    """Render the report after Verify, a re-verification, a revision or the chair's rulings. It is final only once
    every blocking objection has a ruling; until then it is a draft that names them. Returns those objections."""
    held = blocking_open(run)
    run.set(report_hold={"blocking": held, "since": now()} if held else None)
    render.build(run, owner, final=not held)
    return held


def settle_claims(run: Run) -> None:
    """Each claim's status from the rulings on its objections."""
    with run.lock:
        claims = run.claims()
        for c in claims:
            if not c["objections"]:
                continue
            upheld = [o for o in c["objections"] if o.get("ruling") == "成立"]
            if upheld:
                c["status"] = "revised" if any(o.get("revised_claim") for o in upheld) else "upheld"
                rev = next((o.get("revised_claim") for o in upheld if o.get("revised_claim")), None)
                if rev:
                    c["revised_text"] = rev
            elif all(o.get("status") == "ruled" for o in c["objections"]):
                c["status"] = "defended"
        run.save_claims(claims)


def reverify(run_id: str):
    """After a user objection on a finished run: answer, rule, revise if needed, rebuild the report."""
    run = Run(run_id)
    p = Pipeline(run, run.id + "/reverify")
    with run.lock:
        if run.state().get("cancel"):
            return
        run.set(status="running", stage="verify", operation="reverify")
    try:
        n = run.state().get("reverify_round") or next_round(run)
        run.set(reverify_round=n)
        p.resolve_objections(round_tag=str(n))
        p.prepare_final()
        held = publish(run, p.owner)
        with run.lock:
            p.check_cancel()
            p._result()
            p.finish_reviews()
            run.set(status="done", operation=None, reverify_round=None)
            run.event("system", "report", held_text(held) if held else "按新异议复核后，报告已重新生成并定稿",
                      files=p.report_files())
    except procs.Stopped:
        if not run.state().get("cancel"):
            stop_run(run)
    except Blocked as e:
        block_run(run, e.positions)
    except Exception as e:  # noqa: BLE001
        if run.state().get("cancel"):
            return
        ledger.close_active(run, "failed", pipeline_only=True)
        (run.dir / "error.txt").write_text(redact(traceback.format_exc()), encoding="utf-8")
        run.update(lambda s, msg=f"{type(e).__name__}: {e}": s.update(status="failed", error=redact(msg)))
        run.event("system", "error", f"复核失败：{e}")
