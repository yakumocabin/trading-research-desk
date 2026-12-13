"""HTTP API and the team-room UI.

Every /api route except /api/health needs `Authorization: Bearer <token>` (data/api_token.txt).
The server binds to 127.0.0.1 and checks the Host header, so web pages in your browser cannot drive it.
OpenAPI docs: /docs.
"""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import re
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (__version__, agents, commander, config, connect, dashboard, i18n, inbox, jobs, keystore, ledger,
               onboarding, org, performance, prices, procs, projects, quota, repository, room, today)
from .config import api_token, settings
from .pipeline import reverify, run_pipeline, stop_run
from .privacy import diagnostic, redact
from .providers import CLAUDE_TOKEN_ENV, VENDORS, Provider, gemini_usage, key_changed, refresh_all, registry
from .roles import ROLES
from .store import STAGE_ZH, STAGES, Run, now

# The UI is loaded as ES modules, which browsers refuse unless served with a JavaScript MIME type. Some Windows
# registries map .js to text/plain, so register the types explicitly.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

UI = Path(__file__).resolve().parent / "ui"
@asynccontextmanager
async def lifespan(app: FastAPI):
    org.adopt_legacy_defaults()  # a desk set up before positions started empty keeps the holders it ran with
    recover()
    yield


# Every JSON answer goes out through i18n.DeskJSON: in English when the browser asks for it (X-Desk-Lang).
app = FastAPI(lifespan=lifespan, title="Research Desk API", version=__version__, default_response_class=i18n.DeskJSON,
              description="交互式投资研究 agent：TradingAgents 角色分工 + Frame→Ground→Ideas→Plan→Build→Verify + 结论与异议台账。"
                          "除 /api/health 外，所有 /api 路由都需要 `Authorization: Bearer <token>`。")
POOL = ThreadPoolExecutor(max_workers=int(settings()["server"].get("max_parallel_runs", 1)), thread_name_prefix="run")
SIDE = jobs.SIDE
ALLOWED_HOSTS = set(settings()["server"].get("allowed_hosts", ["127.0.0.1", "localhost"]))


@app.middleware("http")
async def host_check(request: Request, call_next):
    host = (request.headers.get("host") or "").split(":")[0].strip("[]")
    if host not in ALLOWED_HOSTS:
        return JSONResponse({"detail": f"host '{host}' not allowed"}, status_code=403)
    return await call_next(request)


app.add_middleware(i18n.LangMiddleware)  # added last, so outermost: each request's language holds for all of it


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if isinstance(exc.detail, str) and i18n.lang() == "en":
        exc = StarletteHTTPException(exc.status_code, i18n.tr(exc.detail), headers=exc.headers)
    return await http_exception_handler(request, exc)


def auth(request: Request):
    h = request.headers.get("authorization", "")
    tok = h[7:].strip() if h.lower().startswith("bearer ") else ""
    if not tok or not secrets.compare_digest(tok, api_token()):
        raise HTTPException(401, "missing or wrong API token (Authorization: Bearer <token>)")


def get_run(run_id: str) -> Run:
    if run_id in (".", "..") or not re.fullmatch(r"[\w.\-]+", run_id):
        raise HTTPException(400, "bad run id")
    r = Run(run_id)
    # Windows finds the folder for any spelling of the id, but locks, jobs and process owners are keyed by the exact
    # id, so another spelling would get a second lock on the same run.json.
    if not r.exists() or r.state().get("id", run_id) != run_id:
        raise HTTPException(404, "run not found")
    return r


# ---- models ----
class RunCreate(BaseModel):
    project: str | None = None
    symbol: str = Field(..., description="Yahoo 代码：600036.SS、0700.HK、AAPL")
    mode: Literal["auto", "gated"] = Field("auto", description="auto 一口气跑完；gated 每个阶段结束后暂停，等 /advance")
    date: str | None = Field(None, description="分析日期 YYYY-MM-DD，默认今天")
    horizon: str = "6–12 个月"
    name: str | None = None
    position: str | None = Field(None, description="你的持仓，例如 “持有 5% 仓位，成本 38 元”")
    question: str | None = Field(None, description="你最关心的问题")
    notes: str | None = None
    rf: float | None = Field(None, description="无风险利率 %（A 股/港股不填则由网络研究员检索）")
    peers: list[str] | None = None
    debate_rounds: int = Field(2, ge=1, le=4)
    risk_rounds: int = Field(2, ge=1, le=3)
    client: str | None = Field(None, description="调用方名称，记录在运行里")


class SpecPatch(BaseModel):
    """The spec-card fields a paused run accepts, with the same limits as a new run, so an edit cannot ask for
    twenty debate rounds."""
    peers: list[str] | None = Field(None, max_length=12)
    rf: float | None = Field(None, ge=-5, le=30)
    rf_source: str | None = Field(None, max_length=200)
    horizon: str | None = Field(None, max_length=60)
    question: str | None = Field(None, max_length=4000)
    notes: str | None = Field(None, max_length=8000)
    position: str | None = Field(None, max_length=1000)
    valuation_method: str | None = Field(None, max_length=60)
    name: str | None = Field(None, max_length=200)
    debate_rounds: int | None = Field(None, ge=1, le=4)
    risk_rounds: int | None = Field(None, ge=1, le=3)
    key_questions: list[str] | None = Field(None, max_length=12)


class Advance(BaseModel):
    spec_patch: SpecPatch | None = Field(None, description="修改规格卡（只在暂停时生效）：peers、rf、horizon、question、notes、valuation_method…")
    note: str | None = None
    stage: str | None = Field(None, description="要批准的闸门（可选）：与当前等待的阶段不同时拒绝，旧页面上的按钮不会批准下一道闸门")


class Objection(BaseModel):
    level: Literal["blocking", "advisory"] | None = None
    claim_id: str
    text: str
    severity: Literal["致命", "重要", "次要"] = "重要"
    process_now: bool = Field(True, description="已完成的运行：立即让作者回应、复核员裁决并重建报告")


EDITABLE = {"peers", "rf", "rf_source", "horizon", "question", "notes", "position", "valuation_method", "name",
            "debate_rounds", "risk_rounds", "key_questions"}


class OrgEdit(BaseModel):
    holder: str
    backups: list[str] = Field(default_factory=list)


class EffortEdit(BaseModel):
    effort: str


class ProviderKey(BaseModel):
    key: str = Field(repr=False)


class ProjectCreate(BaseModel):
    name: str
    symbol: str = ""
    kind: Literal["个股", "行业", "组合", "沙盒"] = "个股"


class ProjectDefaults(BaseModel):
    peers: list[str] | None = None
    rf: float | None = None
    horizon: str | None = None
    debate_rounds: int | None = Field(None, ge=1, le=4)
    risk_rounds: int | None = Field(None, ge=1, le=3)


class ProjectPatch(BaseModel):
    name: str | None = None
    status: str | None = None
    holders: dict[str, str | None] | None = None
    defaults: ProjectDefaults | None = None


class CloneRequest(BaseModel):
    run: str


class Feedback(BaseModel):
    seq: int | None = Field(None, ge=1)
    task: str | None = None
    value: Literal[-1, 1]
    note: str = ""


_FEEDBACK_LOCK = threading.Lock()
_JOBS = {}


def queue_job(run: Run, *, verify: bool = False) -> None:
    """Chain a resume after a stopped worker has released its resources."""
    with run.lock:
        previous = _JOBS.get(run.id)
        ticket = uuid.uuid4().hex
        run.set(status="queued", job=ticket, operation="reverify" if verify else None, blocked=None, error=None)

        def work():
            with run.lock:
                state = run.state()
                if state.get("job") != ticket or state["status"] != "queued":
                    return
                procs.resume(run.id)
                if verify:
                    procs.resume(run.id + "/reverify")
                run.set(cancel=False)
            token = procs.current_owner.set(run.id + "/reverify" if verify else run.id)
            try:
                (reverify if verify else run_pipeline)(run.id)
            finally:
                procs.current_owner.reset(token)

        def submit(_=None):
            with run.lock:
                if run.state().get("job") == ticket:
                    future = (SIDE if verify else POOL).submit(work)
                    _JOBS[run.id] = future
                    def release(done):
                        with run.lock:
                            if _JOBS.get(run.id) is done:
                                _JOBS.pop(run.id, None)
                    future.add_done_callback(release)

        if previous and not previous.done():
            previous.add_done_callback(submit)
        else:
            submit()


def project_or_404(pid: str) -> dict:
    try:
        return projects.get(pid)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "项目不存在") from None


# ---- routes ----
@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


class ConnectCode(BaseModel):
    code: str = Field(max_length=200)


@app.post("/api/connect")
def connect_browser(body: ConnectCode):
    """Trade the one-time code of a start.bat link for the API token (desk/connect.py). Needs no token."""
    if not connect.redeem(body.code):
        raise HTTPException(403, "这个连接链接已经失效：它只能用一次，10 分钟内有效。再运行一次 start.bat 会打开新的链接，"
                                 "也可以粘贴访问令牌。")
    return {"token": api_token()}


@app.post("/api/connect/link", dependencies=[Depends(auth)])
def connect_link():
    """A new one-time link to this desk, for another browser (python -m desk open)."""
    return {"url": connect.link(int(settings()["server"]["port"]), connect.new_code())}


@app.get("/api/setup", dependencies=[Depends(auth)])
def setup_state():
    """What a new desk still needs: programs, logins, positions (the 开始使用 page, desk/onboarding.py)."""
    return onboarding.state()


@app.post("/api/setup/check", dependencies=[Depends(auth)])
def setup_check():
    """Fetch a little market data and compute with it, as the data stage does. A few seconds; no model call."""
    return onboarding.check()


@app.get("/api/providers", dependencies=[Depends(auth)])
def providers(refresh: bool = False):
    out = refresh_all() if refresh else [p.describe() for p in registry().values()]
    effective = {r: [h for h in org.assignment(r)[:1] if h] + org.assignment(r)[1] for r in ROLES}
    effective["default"] = effective["equity"]
    return {"providers": out, "roles": effective,
            "team": {k: {"name": v[0], "en": v[1], "stage": v[2], "lane": v[3], "chain": v[4], "group": v[5]} for k, v in ROLES.items()},
            "stages": [{"id": s, "name": STAGE_ZH[s]} for s in STAGES]}


@app.post("/api/runs", dependencies=[Depends(auth)], status_code=201)
def create_run(body: RunCreate):
    if body.project:
        project_or_404(body.project)
    spec = body.model_dump(exclude={"mode", "client", "project"}, exclude_unset=True)
    spec["symbol"] = spec["symbol"].strip().upper()
    if not spec["symbol"]:
        raise HTTPException(422, "股票代码不能为空")
    spec["date"] = spec.get("date") or date.today().isoformat()
    run = Run.create(spec, body.mode, body.client or "", body.project)
    queue_job(run)
    return {"id": run.id, "status": "queued", "links": links(run.id)}


def links(rid: str) -> dict:
    b = f"/api/runs/{rid}"
    return {"self": b, "events": f"{b}/events", "stream": f"{b}/stream", "claims": f"{b}/claims",
            "report_pdf": f"{b}/report.pdf", "report_html": f"{b}/report.html", "report_json": f"{b}/report.json"}


@app.get("/api/runs", dependencies=[Depends(auth)])
def list_runs(project: str | None = None):
    return {"runs": [row for row in Run.all() if project is None or row["project"] == project]}


@app.get("/api/runs/{run_id}", dependencies=[Depends(auth)])
def run_state(run_id: str):
    r = get_run(run_id)
    s = r.state()
    project = projects.get(s["project"])
    holders = {}
    for role in org.POSITIONS:
        pos = org.position(role, project)
        holders[role] = dict(provider=pos["holder"], label=pos["holder_label"], vendor=pos["vendor"],
                             available=pos["available"], status=pos["status"], source=pos["source"])
    s.update(holders=holders, ledger=ledger.summary(r), links=links(run_id))
    s.pop("job", None)
    return s


@app.get("/api/runs/{run_id}/events", dependencies=[Depends(auth)])
def run_events(run_id: str, after: int = 0):
    return {"events": get_run(run_id).events(after)}


@app.get("/api/runs/{run_id}/stream", dependencies=[Depends(auth)])
async def run_stream(run_id: str, request: Request, after: int = 0):
    """Server-sent events: each event as `data: {json}`; a comment line every 15 s keeps the connection open."""
    r = get_run(run_id)
    language = i18n.lang()  # the stream outlives this call: keep the language it asked for

    async def gen():
        last, idle = after, 0.0
        while True:
            if await request.is_disconnected():
                break
            evs = await asyncio.to_thread(r.events, last)
            for ev in evs:
                last = ev["seq"]
                yield f"id: {ev['seq']}\ndata: {json.dumps(i18n.translate(ev, language), ensure_ascii=False)}\n\n"
            idle = 0.0 if evs else idle + 0.7
            if idle >= 15:
                idle = 0.0
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.7)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/runs/{run_id}/claims", dependencies=[Depends(auth)])
def run_claims(run_id: str):
    return {"claims": get_run(run_id).claims()}


@app.get("/api/runs/{run_id}/sources", dependencies=[Depends(auth)])
def run_sources(run_id: str):
    return {"sources": [{k: v for k, v in s.items() if k != "text"} for s in get_run(run_id).sources()]}


@app.get("/api/runs/{run_id}/sources/{sid}", dependencies=[Depends(auth)])
def run_source(run_id: str, sid: str):
    r = get_run(run_id)
    s = next((x for x in r.sources() if x["id"] == sid), None)
    if not s:
        raise HTTPException(404, "source not found")
    return {**{k: v for k, v in s.items() if k != "text"}, "text": r.source_text(sid)}


@app.get("/api/runs/{run_id}/roles/{role}", dependencies=[Depends(auth)])
def run_role(run_id: str, role: str):
    if not re.fullmatch(r"[\w#~\-]+", role):
        raise HTTPException(400, "bad role")
    o = get_run(run_id).role_output(role)
    if o is None:
        raise HTTPException(404, "no output for this role yet")
    return o


@app.post("/api/runs/{run_id}/advance", dependencies=[Depends(auth)])
def advance(run_id: str, body: Advance):
    r = get_run(run_id)
    with r.lock:
        s = r.state()
        if s["status"] != "paused" or s.get("advance") == s.get("waiting_after"):
            raise HTTPException(409, f"run is {s['status']}, not paused")
        stage = s.get("waiting_after")
        if body.stage and body.stage != stage:
            raise HTTPException(409, f"现在等待批准的是 {stage}，不是 {body.stage}")
        sent = body.spec_patch.model_dump(exclude_unset=True) if body.spec_patch else {}
        patch = redact({k: v for k, v in sent.items() if k in EDITABLE})

        def fn(st):
            st["spec"].update(patch)
            st["advance"] = stage
        r.update(fn)
        if patch or body.note:
            ledger.decision(r, "spec", "你", "修改规格卡：" + "、".join(list(patch) + (["备注"] if body.note else [])), stage)
        ledger.decision(r, "approve", "你", f"批准 {stage.title()}，继续研究", stage)
        if patch:
            r.event("user", "spec", "用户修改了规格卡：" + "、".join(patch), patch=patch)
        if body.note:
            r.update(lambda st: st["spec"].update(notes=((st["spec"].get("notes") or "") + "\n" + redact(body.note)).strip()))
            r.event("user", "note", body.note)
        queue_job(r)  # a paused run holds no worker (see Pipeline.gate), so approval queues it again
    return {"ok": True, "continuing_after": stage}


@app.post("/api/runs/{run_id}/objections", dependencies=[Depends(auth)], status_code=201)
def object_(run_id: str, body: Objection):
    r = get_run(run_id)
    try:
        o = r.add_objection(body.claim_id, "用户", redact(body.text), body.severity, "用户异议", body.level)
    except KeyError:
        raise HTTPException(404, "claim not found") from None
    r.event("user", "objection", f"用户对 {body.claim_id} 提出异议：{body.text}", claim_id=body.claim_id)
    with r.lock:
        s = r.state()
        # Only after the first Verify finished: re-verifying earlier would publish a final report that no reviewer or
        # challenger has seen. Until then the objection waits for Verify (POST /resume continues a stopped run).
        queued = s["status"] in ("done", "failed") and body.process_now and s["stages"]["verify"]["status"] == "done"
        queued = queued and r.id + "/revise" not in jobs.keys(r.id)
        if queued:
            queue_job(r, verify=True)
    return {"objection": o, "reverify_started": queued,
            "note": None if queued else "Verify 阶段会处理这条异议（运行停下时调用 /resume 继续）"}


@app.post("/api/runs/{run_id}/reverify", dependencies=[Depends(auth)])
def reverify_(run_id: str):
    r = get_run(run_id)
    with r.lock:
        s = r.state()
        if s["status"] in dashboard.ACTIVE or r.id + "/revise" in jobs.keys(r.id):
            raise HTTPException(409, "运行或报告修订正在进行")
        if s["stages"]["verify"]["status"] != "done":
            raise HTTPException(409, "首次复核还没有完成：请用「继续」(/resume) 跑完 Verify")
        queue_job(r, verify=True)
    return {"ok": True}


class Ruling(BaseModel):
    ruling: Literal["成立", "驳回"]
    note: str = Field("", max_length=600)


@app.post("/api/runs/{run_id}/objections/{oid}/ruling", dependencies=[Depends(auth)])
def rule_objection(run_id: str, oid: str, body: Ruling):
    """The chair rules on an objection the reviewer left unruled; a blocking one holds the report as a draft."""
    r = get_run(run_id)
    if not re.fullmatch(r"[\w\-]+", oid):
        raise HTTPException(400, "bad objection id")
    with input_errors():
        return room.rule(r, oid, body.ruling, body.note)


@app.post("/api/runs/{run_id}/finalize", dependencies=[Depends(auth)], status_code=202)
def finalize_(run_id: str):
    """Publish the final report of a draft held by blocking objections, once all of them have rulings."""
    r = get_run(run_id)
    with input_errors():
        return room.finalize(r)


@app.post("/api/runs/{run_id}/stop", dependencies=[Depends(auth)])
@app.post("/api/runs/{run_id}/cancel", dependencies=[Depends(auth)])
def cancel(run_id: str):
    r = get_run(run_id)
    with r.lock:
        keys = set(jobs.stop(r.id))
        keys.update(k for k in procs.owners() if k.startswith(r.id + "/"))
        if r.state().get("operation") == "reverify" and r.state()["status"] in dashboard.ACTIVE:
            keys.add(r.id + "/reverify")
        for key in keys:
            procs.stop(key)
        if r.state()["status"] in dashboard.ACTIVE:
            stop_run(r)
        else:
            for t in ledger.read(r)["tasks"]:
                if t["status"] in ("working", "queued") and (t["kind"] != "pipeline" or r.id + "/revise" in keys):
                    ledger.update_task(r, t["id"], status="stopped", finished=now())
                    if t["kind"] == "pipeline":
                        r.roster(t["role_id"], status="stopped", finished=now())
            r.event("system", "stopped", "已停止进行中的对话和任务")
        r.set(job=None)
        if future := _JOBS.get(run_id):
            future.cancel()
    return {"ok": True, "jobs": sorted(keys)}


@app.post("/api/stop-all", dependencies=[Depends(auth)])
def stop_all():
    active = {p.split("/")[0] for p in procs.owners() | set(jobs.keys())}
    stopped = []
    for row in Run.all():
        r = Run(row["id"])
        with r.lock:
            if r.state()["status"] in dashboard.ACTIVE or r.id in active:
                stopped.extend([r.id, *cancel(r.id)["jobs"]])
    return {"stopped": list(dict.fromkeys(stopped + commander.stop()))}


@app.post("/api/runs/{run_id}/resume", dependencies=[Depends(auth)])
def resume(run_id: str):
    r = get_run(run_id)
    with r.lock:
        s = r.state()
        if s["status"] not in ("blocked", "stopped", "failed", "interrupted", "cancelled"):
            raise HTTPException(409, f"当前状态无法继续：{s['status']}")
        r.event("user", "resume", "继续运行（已完成的角色不会重跑）")
        # A stopped re-verification resumes as one only if the first Verify had finished (older runs may say otherwise).
        queue_job(r, verify=s.get("operation") == "reverify" and s["stages"]["verify"]["status"] == "done")
    return {"ok": True}


@app.get("/api/meta", dependencies=[Depends(auth)])
def metadata():
    return org.meta()


@app.get("/api/org", dependencies=[Depends(auth)])
def organization():
    return {"positions": [org.position(r) for r in org.POSITIONS], "providers": [p.describe() for p in registry().values()]}


@app.put("/api/org/{position}", dependencies=[Depends(auth)])
def update_position(position: str, body: OrgEdit):
    try:
        return org.update(position, body.holder, body.backups)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.put("/api/org/{position}/effort", dependencies=[Depends(auth)])
def update_effort(position: str, body: EffortEdit):
    try:
        return org.set_effort(position, body.effort)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post("/api/providers/refresh", dependencies=[Depends(auth)])
def refresh_providers():
    return {"providers": refresh_all()}


def _provider(pid: str) -> Provider:
    p = registry().get(pid)
    if p is None:
        raise HTTPException(404, "没有这个模型来源")
    return p


def _key_provider(pid: str, legacy: bool = False) -> Provider:
    """A source with an API key. legacy: also the Claude sources, whose old saved login token may only be deleted."""
    p = _provider(pid)
    if legacy and p.kind == "claude_cli":
        return p
    if not p.secret:
        raise HTTPException(422, "这个来源用研究台专用登录，没有 API 密钥可填：在「模型来源」页点「登录」。" if p.managed
                            else "这个来源用本机登录，没有 API 密钥可填。")
    return p


def _shared(p: Provider) -> list[str]:
    """The other sources that use the same credential: the same API key, or the desk's same CLI login."""
    return [o.name for o in registry().values() if o.name != p.name and o.group and o.group == p.group]


def _key_updated(p: Provider) -> dict:
    key_changed(p.key_env)
    return {"provider": p.describe(), "shared": _shared(p)}


@app.put("/api/providers/{pid}/key", dependencies=[Depends(auth)])
def put_provider_key(pid: str, body: ProviderKey):
    p = _key_provider(pid)
    try:
        keystore.save(p.key_env, body.key)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return _key_updated(p)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default validation details can echo a malformed request body.
    if request.scope.get("endpoint") is put_provider_key:
        return i18n.DeskJSON({"detail": "请提供字符串类型的密钥。"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.delete("/api/providers/{pid}/key", dependencies=[Depends(auth)])
def delete_provider_key(pid: str):
    p = _key_provider(pid, legacy=True)
    keystore.delete(p.key_env)
    return _key_updated(p)


@app.post("/api/providers/{pid}/test", dependencies=[Depends(auth)])
def test_provider_key(pid: str):
    p = _provider(pid)
    if p.agent:  # a CLI keeps its own login: a one-word reply proves it
        return p.check_login()
    return _key_provider(pid).check_key()


def _login_provider(pid: str) -> Provider:
    p = _provider(pid)
    if not p.managed:
        raise HTTPException(422, "这个来源没有研究台专用的登录。")
    return p


def _login_view(p: Provider, **extra) -> dict:
    return {**extra, "provider": p.describe(), "shared": _shared(p)}


@app.post("/api/providers/{pid}/login", dependencies=[Depends(auth)])
def provider_login(pid: str):
    """Open the CLI's own login in a window on this computer (agents.start_signin). You sign in in the browser; the
    CLI keeps the login in the desk's folder. GET on the same path reports how it is going."""
    p = _login_provider(pid)
    binary = p.binary()
    if not binary:
        raise HTTPException(409, p.how_to_enable)
    try:
        agents.start_signin(p.kind, binary)
    except agents.AgentError as exc:
        raise HTTPException(409, str(exc)) from None
    except OSError as exc:
        raise HTTPException(500, f"没能打开登录窗口（{type(exc).__name__}）。可以复制卡片上的命令，在自己的 PowerShell 里运行。") from None
    return _login_view(p)


@app.get("/api/providers/{pid}/login", dependencies=[Depends(auth)])
def provider_login_state(pid: str):
    return _login_view(_login_provider(pid))


@app.post("/api/providers/{pid}/logout", dependencies=[Depends(auth)])
def provider_logout(pid: str):
    """Sign the desk out of this CLI (your own Claude Code or Codex stays signed in). Without a desk login, a Claude
    source may still run on the old saved token: then that token is deleted instead."""
    p = _login_provider(pid)
    info = p.login_info()
    if info["signed_in"]:
        ok, message = agents.logout(p.kind, p.binary())
    elif info["legacy"] and info["legacy"]["source"] == "saved":
        keystore.delete(CLAUDE_TOKEN_ENV)
        key_changed(CLAUDE_TOKEN_ENV)
        ok, message = True, "已删除旧的登录令牌。"
    elif info["legacy"]:
        ok, message = False, f"旧令牌来自环境变量 {CLAUDE_TOKEN_ENV}，研究台删不掉：请自己去掉这个变量。"
    else:
        ok, message = True, "研究台本来就没有登录。"
    return _login_view(p, ok=ok, message=message)


@app.get("/api/quota", dependencies=[Depends(auth)])
def quota_info():
    return {"vendors": quota.vendors([p.vendor for p in registry().values()], VENDORS, gemini=gemini_usage())}


@app.get("/api/working", dependencies=[Depends(auth)])
def working():
    return {"items": dashboard.working()}


@app.get("/api/projects", dependencies=[Depends(auth)])
def list_projects():
    rows = Run.all()
    quotes = prices.series(r["symbol"] for r in rows if (r.get("result") or {}).get("plan"))
    return {"projects": [dashboard.project_view(p, rows, quotes=quotes) for p in projects.all_projects()]}


@app.get("/api/hub", dependencies=[Depends(auth)])
def hub():
    vendors = {}
    for p in registry().values():
        row = vendors.setdefault(p.vendor, dict(id=p.vendor, name=VENDORS.get(p.vendor, p.vendor), available=False, providers=0))
        row["providers"] += 1
        row["available"] |= p.available()[0]
    return dict(online=True, version=__version__, host=f"127.0.0.1:{settings()['server']['port']}",
                vendors=list(vendors.values()), working=len(dashboard.working()),
                needs_you=inbox.snapshot()["count"])


@app.post("/api/projects", dependencies=[Depends(auth)], status_code=201)
def create_project(body: ProjectCreate):
    try:
        return projects.create(body.name, body.symbol, body.kind)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get("/api/projects/{pid}", dependencies=[Depends(auth)])
def project_detail(pid: str):
    return dashboard.project_view(project_or_404(pid), Run.all(), detail=True)


@app.patch("/api/projects/{pid}", dependencies=[Depends(auth)])
def patch_project(pid: str, body: ProjectPatch):
    project_or_404(pid)
    try:
        return projects.patch(pid, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post("/api/projects/{pid}/clone", dependencies=[Depends(auth)], status_code=201)
def clone_run(pid: str, body: CloneRequest):
    project_or_404(pid)
    try:
        run = projects.clone(get_run(body.run), pid)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"id": run.id, "project": pid, "sample": True, "links": links(run.id)}


@app.get("/api/runs/{run_id}/tasks", dependencies=[Depends(auth)])
def tasks(run_id: str):
    return {"tasks": ledger.read(get_run(run_id))["tasks"]}


@app.get("/api/runs/{run_id}/decisions", dependencies=[Depends(auth)])
def decisions(run_id: str):
    return {"decisions": ledger.read(get_run(run_id))["decisions"]}


@app.get("/api/runs/{run_id}/findings", dependencies=[Depends(auth)])
def findings(run_id: str):
    return ledger.findings(get_run(run_id))


@app.post("/api/runs/{run_id}/feedback", dependencies=[Depends(auth)], status_code=201)
def feedback(run_id: str, body: Feedback):
    r = get_run(run_id)
    if (body.seq is None) == (body.task is None):
        raise HTTPException(422, "请指定一条消息或一个任务")
    if body.task is not None and not any(t["id"] == body.task for t in ledger.read(r)["tasks"]):
        raise HTTPException(404, "任务不存在")
    if body.seq is not None and not any(e["seq"] == body.seq for e in r.events(body.seq - 1)):
        raise HTTPException(404, "消息不存在")
    entry = redact(body.model_dump(exclude_none=True)) | {"run": run_id, "project": r.state()["project"], "t": now()}
    with _FEEDBACK_LOCK, (config.DATA / "feedback.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"ok": True}


class ChannelBody(BaseModel):
    channel: str = "all"


class Chat(ChannelBody):
    text: str = Field(min_length=1)
    to: list[str] = Field(default_factory=list)
    mode: Literal["brief", "deep"] = "brief"


class TaskCreate(BaseModel):
    title: str = Field(min_length=1)
    owner: str
    kind: Literal["analysis", "compute"] = "analysis"
    detail: str = ""
    approve: bool = False


class Revision(BaseModel):
    note: str = ""


class Message(BaseModel):
    text: str = Field(min_length=1)


class TodayCreate(Message):
    tag: str = ""


class TodayPatch(BaseModel):
    text: str | None = None
    tag: str | None = None
    done: bool | None = None


@contextmanager
def input_errors():
    try:
        yield
    except jobs.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from None


@app.post("/api/runs/{run_id}/chat", dependencies=[Depends(auth)], status_code=202)
def chat(run_id: str, body: Chat):
    with input_errors():
        return room.chat(get_run(run_id), body.text, body.channel, body.to, body.mode)


@app.post("/api/runs/{run_id}/chat/to-tasks", dependencies=[Depends(auth)], status_code=202)
def to_tasks(run_id: str, body: ChannelBody):
    with input_errors():
        return room.to_tasks(get_run(run_id), body.channel)


@app.post("/api/runs/{run_id}/tasks", dependencies=[Depends(auth)], status_code=201)
def create_task(run_id: str, body: TaskCreate):
    r = get_run(run_id)
    with input_errors(), r.lock:
        task = room.propose(r, body.model_dump())
        return room.decide_task(r, task["id"], True) if body.approve else task


@app.post("/api/runs/{run_id}/tasks/{tid}/approve", dependencies=[Depends(auth)], status_code=202)
def approve_task(run_id: str, tid: str):
    with input_errors():
        return room.decide_task(get_run(run_id), tid, True)


@app.post("/api/runs/{run_id}/tasks/{tid}/reject", dependencies=[Depends(auth)])
def reject_task(run_id: str, tid: str):
    with input_errors():
        return room.decide_task(get_run(run_id), tid, False)


@app.post("/api/runs/{run_id}/tasks/{tid}/review", dependencies=[Depends(auth)], status_code=202)
def review_task_again(run_id: str, tid: str):
    """Review a finished task again after its review failed or was stopped."""
    with input_errors():
        return room.retry_review(get_run(run_id), tid)


@app.post("/api/runs/{run_id}/revise", dependencies=[Depends(auth)], status_code=202)
def revise(run_id: str, body: Revision):
    with input_errors():
        return room.revise(get_run(run_id), redact(body.note))


@app.get("/api/inbox", dependencies=[Depends(auth)])
def get_inbox():
    return inbox.snapshot()


@app.get("/api/today", dependencies=[Depends(auth)])
def get_today():
    return today.read()


@app.post("/api/today", dependencies=[Depends(auth)], status_code=201)
def add_today(body: TodayCreate):
    with input_errors():
        return today.edit("add", **body.model_dump())


@app.patch("/api/today/{ident}", dependencies=[Depends(auth)])
def update_today(ident: str, body: TodayPatch):
    with input_errors():
        return today.edit("patch", ident, **body.model_dump(exclude_none=True))


@app.delete("/api/today/{ident}", dependencies=[Depends(auth)])
def delete_today(ident: str):
    with input_errors():
        return today.edit("delete", ident)


@app.post("/api/today/clear", dependencies=[Depends(auth)])
def clear_today():
    return today.edit("clear")


@app.get("/api/commander", dependencies=[Depends(auth)])
def get_commander(after: int = 0):
    return commander.read(after)


@app.post("/api/commander", dependencies=[Depends(auth)], status_code=202)
def ask_commander(body: Message):
    with input_errors():
        return commander.post(body.text)


@app.delete("/api/commander", dependencies=[Depends(auth)])
def clear_commander():
    return commander.clear()


@app.get("/api/performance", dependencies=[Depends(auth)])
def get_performance(project: str | None = None, days: int = 30):
    if not 1 <= days <= 36500:
        raise HTTPException(422, "天数须在 1 至 36500 之间")
    if project:
        project_or_404(project)
    return performance.report(project, days)


@app.get("/api/repository", dependencies=[Depends(auth)])
def get_repository(q: str = "", project: str | None = None):
    return repository.search(q, project)


def _report_file(run_id: str, key: str) -> Path:
    r = get_run(run_id)
    rep = r.state().get("report") or {}
    if not rep.get(key):
        raise HTTPException(404, "report not built yet")
    return r.dir / rep[key]


@app.get("/api/runs/{run_id}/report.pdf", dependencies=[Depends(auth)])
def report_pdf(run_id: str):
    p = _report_file(run_id, "pdf")
    return FileResponse(p, media_type="application/pdf", filename=p.name)


@app.get("/api/runs/{run_id}/report.html", dependencies=[Depends(auth)])
def report_html(run_id: str):
    return HTMLResponse(_report_file(run_id, "html").read_text(encoding="utf-8"))


# The report itself is the research, in Chinese: a plain JSONResponse, never translated.
@app.get("/api/runs/{run_id}/report.json", dependencies=[Depends(auth)], response_class=JSONResponse)
def report_json(run_id: str):
    p = get_run(run_id).dir / "report" / "report.json"
    if not p.exists():
        raise HTTPException(404, "report not built yet")
    return json.loads(p.read_text(encoding="utf-8"))


# ---- UI ----
# "no-cache" makes the browser revalidate (a cheap 304 when unchanged), so an updated UI is never mixed with stale modules.
NO_CACHE = {"Cache-Control": "no-cache"}


class UIFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.update(NO_CACHE)
        return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(UI / "index.html", headers=NO_CACHE)


app.mount("/ui", UIFiles(directory=UI), name="ui")


def recover():
    """Runs that were in progress when the server stopped are marked interrupted (POST /resume continues them).
    A paused run is left as it is: it waits for /advance without a worker, so a restart loses nothing."""
    import os

    from .store import pid_alive
    projects.migrate()
    commander.recover()
    for meta in Run.all():
        try:
            if meta["status"] in ("running", "queued"):
                r = Run(meta["id"])
                pid = r.state().get("pid")
                if pid and pid != os.getpid() and pid_alive(pid):
                    continue  # another process (e.g. `python -m desk run`) is executing it
                ledger.close_active(r, "stopped")
                r.update(lambda s: s.update(status="interrupted"))
                r.event("system", "interrupted", "服务重启，运行中断；调用 resume 可以从断点继续")
            room.recover(Run(meta["id"]))
        except Exception as exc:  # noqa: BLE001 - one damaged run folder must not keep the desk from starting
            logging.getLogger("desk").warning("recover %s: %s", meta["id"], diagnostic(f"{type(exc).__name__}: {exc}", 300))
    threading.Thread(target=lambda: [p.available() for p in registry().values()], daemon=True).start()
