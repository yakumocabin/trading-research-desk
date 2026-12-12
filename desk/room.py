"""Channel conversations, proposed tasks, independent review and report revisions."""
from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, evidence, jobs, ledger, org, procs, projects, roles
from .engineer import is_plain, read_plain
from .model_jobs import ask, compact
from .pipeline import Blocked, Pipeline, blocking_open, held_text, next_round, publish, settle_claims
from .privacy import diagnostic, redact
from .store import Run, now

CHANNELS = {c["id"]: c for c in org.meta()["channels"]}


def route(channel: str, to: list[str]) -> list[str]:
    if channel not in CHANNELS:
        raise ValueError("未知频道")
    if to == ["*"]:
        return [r for r in CHANNELS[channel]["members"]
                if channel != "all" or r not in ("engineer", "commander")]
    if len(to) > 4 or any(r not in org.POSITIONS for r in to):
        raise ValueError("请指定最多四个有效岗位")
    return list(dict.fromkeys(to)) or [CHANNELS[channel]["lead"]]


def conversation(run: Run, channel: str, limit: int, after: int = 0, end: int | None = None) -> list[dict]:
    return [{k: (e["text"][:1000] if k == "text" else e.get(k)) for k in ("seq", "who", "text")}
            for e in run.events(after) if e.get("channel") == channel and e["kind"] in ("user_msg", "chat")
            and (end is None or e["seq"] <= end)][-limit:]


def context(run: Run, role: str) -> str:
    state = run.state()
    previous = run.role_output(role)
    if previous is None:
        roster = [k for k, r in state["roster"].items() if r.get("role") == role and r.get("status") == "done"]
        previous = run.role_output(roster[-1]) if roster else {}
    pm = run.role_output("portfolio_manager") or {}
    return (f"岗位：{org.POSITIONS[role]['name']}。职责：{org.POSITIONS[role]['duty']}。\n{roles.brief(role)[:1200]}\n"
            f"规格卡：{compact(state['spec'], 2200)}\n当前结论：{compact(state.get('result'), 1500)}\n"
            f"本人此前输出：{compact(previous, 1800)}\n组合经理：{compact(pm, 1600)}\n"
            f"来源清单：{compact([(s['id'], s['title']) for s in run.sources()], 3000)}\n"
            "数字注明 [S#]、[计算] 或 [推断]。中文回答。")


def _draft(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError("任务格式不正确")
    title = str(item.get("title") or "").strip()
    owner, kind = item.get("owner"), item.get("kind", "analysis")
    if not title or owner not in org.POSITIONS or kind not in ("analysis", "compute"):
        raise ValueError("任务需要标题、有效岗位和类型")
    return dict(title=redact(title), owner=owner, kind=kind, detail=redact(str(item.get("detail") or title)))


def chat(run: Run, text: str, channel: str, to: list[str], mode: str) -> dict:
    targets = route(channel, to)
    project = projects.get(run.state()["project"])
    with run.lock:
        message = run.event("user", "user_msg", text, channel=channel, to=to, mode=mode)
        seq = message["seq"]

        def work(key):
            def reply(role, suffix="", instruction="最多三句话。"):
                who = f"{role}~chat{seq}{suffix}"
                fields = dict(channel=channel, reply_to=seq, mode=mode, role=role, model=None, vendor=None)
                with run.lock:
                    procs.check(key)
                    run.event(who, "working", org.POSITIONS[role]["name"] + "正在回答", **fields)
                try:
                    history = conversation(run, channel, 20, end=seq)
                    history.extend({"who": e["who"], "text": e["text"][:1600]} for e in run.events(seq)
                                   if e["kind"] == "chat" and e.get("reply_to") == seq)
                    prompt = (context(run, role) + "\n频道最近对话：" + compact(history[-20:], 12000)
                              + "\n用户的问题：" + text + "\n" + instruction
                              + '\n输出 JSON {"reply_md":"正文","ask":[],"suggested_tasks":[{"title":"","owner":"岗位 id",'
                                '"kind":"analysis|compute","detail":""}]}。岗位列表：' + ", ".join(org.POSITIONS))
                    data, p = ask(role, project, prompt, key)
                    if not isinstance(data.get("reply_md"), str) or not data["reply_md"].strip():
                        raise ValueError("回复缺少正文")
                    suggestions = [_draft(x) for x in data.get("suggested_tasks") or []]
                    with run.lock:
                        procs.check(key)
                        fields.update(model=p.label, vendor=p.vendor)
                        run.event(who, "chat", data["reply_md"], suggested_tasks=suggestions, **fields)
                    return data.get("ask") or []
                except Exception as exc:
                    run.event(who, "error", diagnostic(str(exc), 600), **fields)
                    return None

            if to == ["*"] or mode == "brief":
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda r: reply(r, instruction="用一两句话回答。" if to == ["*"] else "最多三句话。"), targets))
                return
            lead = targets[0]
            asked = reply(lead, instruction="充分回答，可在 ask 点名至多两个岗位讨论。")
            if asked is None:
                return
            others = list(dict.fromkeys([*targets[1:], *[r for r in asked if r in org.POSITIONS and r != lead][:2]]))
            for role in others:
                reply(role, "f", "阅读前面回答，给出自己的判断，可以反对。")
            reply(lead, "s", "阅读前面回答，用两三句话收束讨论。")

        jobs.submit(f"{run.id}/chat-{seq}", work, lambda error: run.event("system", "error", error, channel=channel))
    return {"seq": seq, "routed_to": targets}


def _event(run: Run, task: dict, status: str, text: str) -> None:
    run.event("system", "task", text, task=task["id"], tasks=[task["id"]], channel=task["channel"], status=status)


def propose(run: Run, item: dict, origin: str = "user", channel: str | None = None, emit: bool = True) -> dict:
    item = _draft(item)
    with run.lock:
        task = ledger.new_task(run, item["owner"], item["detail"], title=item["title"], kind=item["kind"],
                               status="proposed", origin=origin, channel=channel or org.channel_for(item["owner"]),
                               review=dict(status="pending", task=None, findings=[]))
        if emit:
            _event(run, task, "proposed", "新任务等待批准：" + task["title"])
        return task


def to_tasks(run: Run, channel: str) -> dict:
    lead = route(channel, [])[0]
    with run.lock:
        last = run.state().get("task_cursors", {}).get(channel, 0)
        messages = conversation(run, channel, 40, last)
        if not messages:
            raise jobs.Conflict("本频道没有可整理的新讨论")
        def work(key):
            prompt = (context(run, lead) + "\n将讨论整理为一至五个任务。负责人必须来自：" + ", ".join(org.POSITIONS)
                      + '\n输出 {"tasks":[{"title":"","owner":"","kind":"analysis|compute","detail":""}]}\n'
                      + compact(messages, 24000))
            data, _ = ask(lead, projects.get(run.state()["project"]), prompt, key)
            drafts = [_draft(x) for x in (data.get("tasks") or [])[:5]]
            if not drafts:
                raise ValueError("没有生成有效任务")
            with run.lock:
                procs.check(key)
                ids = [propose(run, d, "chat", channel, False)["id"] for d in drafts]
                run.update(lambda s: s.setdefault("task_cursors", {}).update({channel: messages[-1]["seq"]}))
                run.event(lead, "task", f"{org.POSITIONS[lead]['name']}把讨论整理成 {len(ids)} 个任务，等你批准",
                          channel=channel, tasks=ids, task=ids[0], status="proposed")
        jobs.submit(f"{run.id}/to-tasks-{channel}", work, lambda err: run.event(lead, "error", err, channel=channel))
    return {"ok": True}


def get_task(run: Run, tid: str) -> dict:
    for t in ledger.read(run)["tasks"]:
        if t["id"] == tid:
            return t
    raise KeyError("任务不存在")


def _execute(run: Run, task: dict, key: str) -> None:
    tid, role = task["id"], task["owner"]
    project = projects.get(run.state()["project"])
    fields = dict(task=tid, channel=task["channel"], role=role)
    who = f"{role}~{tid}"
    start = time.monotonic()

    def started(provider):
        with run.lock:
            procs.check(key)
            fields.update(model=provider.label, vendor=provider.vendor)
            ledger.update_task(run, tid, holder=provider.name, model=provider.label, vendor=provider.vendor)

    with run.lock:
        procs.check(key)
        ledger.update_task(run, tid, status="working", started=now())
        run.event(who, "working", "开始处理：" + task["title"], **fields)
    source = ""
    sid = None
    if task["kind"] == "compute":
        wd = run.dir / "work" / tid
        with run.lock:
            wd.mkdir(exist_ok=True, parents=True)
        prompt = (f"只计算，不做投资判断。每个数字注明来源文件或算式。读取 ../../ground/，使用 {config.path('ta_python')} "
                  f"运行 Python。将脚本、result.json 和 result.md 保存在当前目录。你在沙盒里：只能写当前目录；联网只能访问"
                  f"数据源白名单里的域名（雅虎财经、SEC EDGAR、巨潮资讯、港交所披露易、FRED 等），其他地址会被拦截，"
                  f"所以优先用 ../../ground/ 里已有的数据。任务：{task['detail']}")
        _, engineer = ask("engineer", project, prompt, key, wd, compute=True, reads=(run.dir / "ground",))
        md = wd / "result.md"
        try:  # plain files only: the desk reads them outside the sandbox, so a link left here must not lead elsewhere
            report = read_plain(wd, "result.md")
            json.loads(read_plain(wd, "result.json"))
        except (OSError, ValueError) as exc:
            raise ValueError("执行端未交付可用的计算结果：" + str(exc)[:200]) from None
        if not any(is_plain(wd, p.name) for p in wd.glob("*.py")) or not report.strip():
            raise ValueError("执行端未交付脚本和计算结果")
        with run.lock:
            procs.check(key)
            sid = run.add_source(task["title"], "执行端 · " + engineer.label, now()[:10],
                                 file=md.relative_to(run.dir).as_posix(), kind="计算")
            source = f"\n计算结果 [{sid}]：\n" + report[:14000]
    evidence_text = roles.sources_block(run, [s["id"] for s in run.sources()[-8:]], cap=1200)[:14000]
    prompt = (context(run, role) + "\n资料：\n" + evidence_text + source + "\n任务：" + task["detail"] + "\n请给出依据与结论，输出 JSON："
              + '{"result_md":"正文","one_liner":"摘要",' + roles.CLAIMS_SCHEMA + "}")
    data, _ = ask(role, project, prompt, key, started=started, schema="task")
    if not isinstance(data.get("result_md"), str) or not data["result_md"].strip():
        raise ValueError("分析缺少正文")
    with run.lock:
        procs.check(key)
        added = run.add_claims(role, task["stage"], data.get("claims") or [], task=tid)
        result = ledger.result_fields(data, added)
        if sid and sid not in result["sources"]:
            result["sources"].append(sid)
        ledger.update_task(run, tid, **result, finished=now(), status="done", seconds=round(time.monotonic()-start))
        run.event(who, "post", data.get("one_liner") or task["title"], body=data["result_md"], claims=result["claims"], **fields)
        _event(run, task, "done", "任务分析完成：" + task["title"])
        _queue_review(run, task)


def _queue_review(run: Run, task: dict) -> dict:
    tid = task["id"]
    review = ledger.new_task(run, "reviewer", "审阅 " + tid, title="审阅 " + tid, kind="review", origin=task["origin"],
                             parent=tid, reviews=tid, status="queued")
    ledger.update_task(run, tid, review=dict(status="pending", task=review["id"], findings=[]))
    _event(run, review, "queued", "已交给复核员审阅")
    jobs.submit(f"{run.id}/task-{review['id']}", lambda k: _review(run, task, review, k),
                lambda e: _fail(run, review, e))
    return review


def retry_review(run: Run, tid: str) -> dict:
    """Review a finished task again after its review failed or was stopped; the analysis itself is kept."""
    with run.lock:
        t = get_task(run, tid)
        if t["kind"] not in ("analysis", "compute") or t["status"] != "done" \
                or t["review"]["status"] not in ("failed", "stopped"):
            raise jobs.Conflict("只有复核失败或被停止的已完成任务可以重新复核")
        _queue_review(run, t)
        return get_task(run, tid)


def _review(run: Run, parent: dict, task: dict, key: str) -> None:
    tid = task["id"]
    who = f"reviewer~{tid}"
    with run.lock:
        procs.check(key)
        ledger.update_task(run, tid, status="working", started=now())
        run.event(who, "working", task["title"], channel="verify", task=tid, role="reviewer")
        t = get_task(run, parent["id"])
        ids = set(t["claims"])
        evidence.check_claims(run, ids)
        claims = [c for c in run.claims() if c["id"] in ids]
    prompt = (context(run, "reviewer") + "\n独立复核以下任务、来源与机器核对结果。\n" + t["result_md"][:8000]
              + compact(claims, 10000) + "\n" + roles.sources_block(run, t["sources"][:6], cap=1600)[:12000]
              + '\n输出 {"verdict":"通过|有异议","findings":[{"claim_id":"","severity":"致命|重要|次要","kind":"","text":""}]}')
    def started(p):
        with run.lock:
            procs.check(key)
            ledger.update_task(run, tid, holder=p.name, model=p.label, vendor=p.vendor)
    data, provider = ask("reviewer", projects.get(run.state()["project"]), prompt, key, started=started)
    # Models do not always keep the verdict label and the findings list consistent. Findings that point at this
    # task's claims are filed as objections (F ids); the rest are kept in the review note instead of failing the job.
    items = data.get("findings") if isinstance(data.get("findings"), list) else []
    items = [o for o in items if isinstance(o, dict) and str(o.get("text") or "").strip()]
    valid = [o for o in items if o.get("claim_id") in ids]
    loose = [o for o in items if o.get("claim_id") not in ids]
    stated = data.get("verdict") if data.get("verdict") in ("通过", "有异议") else None
    verdict = "有异议" if valid else (stated or ("有异议" if loose else "通过"))
    note = verdict
    if loose:
        note += "\n\n未能对应到本任务结论的意见（未计入异议台账）：\n" + "\n".join(f"- {o['text']}" for o in loose)

    def severity(o):
        return o.get("severity") if o.get("severity") in ("致命", "重要", "次要") else "重要"

    with run.lock:
        procs.check(key)
        fids = [run.add_objection(o["claim_id"], "复核员", str(o["text"]), severity(o), str(o.get("kind") or ""),
                                  vendor=provider.vendor, task=tid)["fid"]
                for o in valid]
        ledger.update_task(run, tid, status="done", result_md=note, finished=now())
        ledger.update_task(run, parent["id"], review=dict(status="objected" if verdict == "有异议" else "passed",
                                                         task=tid, findings=fids))
        lead = verdict + (f"：{len(fids)} 条异议已入台账" if fids else "") + (f"，另有 {len(loose)} 条一般意见" if loose else "")
        run.event(who, "post", lead, body=note if loose else "", channel="verify", role="reviewer", task=tid,
                  model=provider.label, vendor=provider.vendor)
        _event(run, task, "done", "复核完成：" + verdict)


def _fail(run: Run, task: dict, error: str) -> None:
    with run.lock:
        status = "stopped" if error == "已被你停止" or get_task(run, task["id"])["status"] == "stopped" else "failed"
        ledger.update_task(run, task["id"], status=status, error=error, finished=now())
        _review_ended(run, task, status)
        run.event(f"{task['owner']}~{task['id']}", "error", error, role=task["owner"], channel=task["channel"], task=task["id"])
        _event(run, task, status, error)


def _review_ended(run: Run, task: dict, status: str) -> None:
    """A review that failed or stopped says so on the task it reviews (which can then be reviewed again),
    instead of leaving it waiting for review forever."""
    if task.get("reviews"):
        parent = get_task(run, task["reviews"])
        if parent["review"].get("task") == task["id"] and parent["review"]["status"] == "pending":
            ledger.update_task(run, parent["id"], review=dict(status=status, task=task["id"], findings=[]))


def decide_task(run: Run, tid: str, approve: bool) -> dict:
    with run.lock:
        t = get_task(run, tid)
        if t["status"] != "proposed":
            raise jobs.Conflict("仅待批准任务可处理")
        status = "queued" if approve else "rejected"
        text = ("已批准：" if approve else "已拒绝：") + t["title"]
        ledger.update_task(run, tid, status=status)
        ledger.decision(run, "tasks", "你", text, t["stage"], [tid])
        _event(run, t, status, text)
        if approve:
            jobs.submit(f"{run.id}/task-{tid}", lambda key: _execute(run, t, key), lambda e: _fail(run, t, e))
        return get_task(run, tid)


RULINGS = ("成立", "驳回")


def _idle(run: Run, what: str) -> dict:
    state = run.state()
    if state["status"] != "done":
        raise jobs.Conflict(f"研究完成后才能{what}")
    if run.id + "/revise" in jobs.keys(run.id):
        raise jobs.Conflict("报告正在修订或定稿，完成后再试")
    return state


def rule(run: Run, oid: str, ruling: str, note: str = "") -> dict:
    """The chair (you) rules on an objection the reviewer left open, most often a blocking one holding the report."""
    if ruling not in RULINGS:
        raise ValueError("裁决只能是「成立」或「驳回」")
    with run.lock:
        _idle(run, "裁决异议")
        claims = run.claims()
        hit = next(((c, o) for c in claims for o in c["objections"] if oid in (o["id"], o.get("fid"))), None)
        if hit is None:
            raise KeyError("异议不存在")
        claim, o = hit
        if o.get("ruling") or o.get("status") == "ruled":
            raise jobs.Conflict("这条异议已经裁决过")
        o.update(ruling=ruling, ruling_note=("投委会主席：" + note.strip()) if note.strip() else "投委会主席裁决",
                 status="ruled", ruled_at=now(), ruled_by="你")
        run.save_claims(claims)
        settle_claims(run)
        name = o.get("fid") or o["id"]
        ledger.decision(run, "ruling", "你", f"{name} 裁决{ruling}" + (f"：{note.strip()[:80]}" if note.strip() else ""),
                        "verify", [])
        run.event("你", "ruling", f"裁决 {name}（针对 {claim['id']}）：{ruling}", objection=name, ruling=ruling)
        left = blocking_open(run)
    return {"objection": o, "blocking_left": left}


def finalize(run: Run) -> dict:
    """Publish the final report once every blocking objection has a ruling. No model is called."""
    with run.lock:
        state = _idle(run, "定稿")
        if not state.get("report_hold"):
            raise jobs.Conflict("报告不在等待裁决的初稿状态")
        left = blocking_open(run)
        if left:
            raise jobs.Conflict(f"还有 {len(left)} 条阻断异议没有裁决：" + "、".join(left[:6]))

        def work(key):
            pipe = Pipeline(run, key)
            pipe.prepare_final()
            held = publish(run, key)
            with run.lock:
                procs.check(key)
                pipe._result()
                run.event("system", "report", held_text(held) if held else "阻断异议都已裁决，报告已定稿",
                          files=pipe.report_files())

        def failed(error):
            run.event("system", "error", "定稿失败：" + error)

        jobs.submit(f"{run.id}/revise", work, failed)  # the revise key: one report-changing job at a time
    return {"ok": True}


def revise(run: Run, note: str) -> dict:
    with run.lock:
        if run.state()["status"] != "done":
            raise jobs.Conflict("研究完成后才能修订报告")
        def work(key):
            tasks = [dict(id=t["id"], text=t["result_md"][:3200], review=t["review"]) for t in ledger.read(run)["tasks"]
                     if t["kind"] in ("compute", "analysis") and t["status"] == "done" and t["review"]["status"] in ("passed", "objected")]
            findings = [f for f in ledger.findings(run)["findings"] if f["status"] in ("open", "answered")]
            prompt = note + "\n已复核任务：" + compact(tasks, 24000) + "\n未解决异议：" + compact(findings, 12000)
            pipe = Pipeline(run, key)
            with run.lock:
                procs.check(key)
                # A retry of an interrupted revision reuses its round (and the saved decision) only for the very same
                # inputs: same note, same reviewed tasks, same open objections.
                inputs = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
                pending = run.state().get("pending_room_revision") or {}
                if pending.get("inputs") == inputs:
                    tag = pending["tag"]
                else:
                    tag = str(next_round(run))
                    run.set(pending_room_revision={"tag": tag, "note": note, "inputs": inputs})
            try:
                pipe.decide(prompt, round_tag=tag)
            except Blocked as exc:
                raise ValueError("组合经理不可用：" + exc.positions[0]["reason"]) from None
            pipe.prepare_final()
            held = publish(run, key)
            with run.lock:
                procs.check(key)
                pipe._result()
                run.set(pending_room_revision=None)
                run.event("system", "report", "报告已修订" + ("；" + held_text(held) if held else "并定稿"),
                          files=pipe.report_files())
                run.event("system", "done", "修订完成")
        def failed(error):
            with run.lock:
                for t in ledger.read(run)["tasks"]:
                    if "~revision" in t["role_id"] and t["status"] in ("working", "queued"):
                        ledger.update_task(run, t["id"], status="failed", error=error, finished=now())
                        run.roster(t["role_id"], status="failed", error=error)
                run.event("system", "error", error)
        jobs.submit(f"{run.id}/revise", work, failed)
    return {"ok": True}

def recover(run: Run) -> None:
    """Reconcile side work left behind by a server restart, including chat typing indicators."""
    with run.lock:
        # Pipeline tasks too once the run itself is not active: a decision revision (room.revise) runs beside a
        # finished run and would otherwise stay "working" forever.
        active = run.state()["status"] in ("queued", "running", "paused")
        for t in ledger.read(run)["tasks"]:
            if t["status"] in ("working", "queued") and (t["kind"] != "pipeline" or not active):
                ledger.update_task(run, t["id"], status="stopped", error="服务重启，任务中断", finished=now())
                _event(run, t, "stopped", "服务重启，任务中断")
                _review_ended(run, t, "stopped")
        pending = {}
        for e in run.events():
            if "~chat" in e["who"]:
                if e["kind"] == "working":
                    pending[e["who"]] = e
                elif e["kind"] in ("chat", "error"):
                    pending.pop(e["who"], None)
        for who, ev in pending.items():
            run.event(who, "error", "服务重启，回复中断", **{k: ev.get(k) for k in ("channel", "reply_to", "mode", "role")})
