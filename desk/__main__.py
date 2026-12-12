"""python -m desk serve | token | providers | run SYMBOL [...] | report RUN_ID"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="desk", description="Research Desk")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="start the API and the team-room UI")
    sub.add_parser("token", help="show the API token file location")
    sub.add_parser("migrate", help="assign historical runs and rebuild missing ledgers")
    clone = sub.add_parser("clone", help="copy a run into a project")
    clone.add_argument("run_id")
    clone.add_argument("--project", required=True)
    sub.add_parser("providers", help="which models are available")
    r = sub.add_parser("run", help="run one study in this process (no server)")
    r.add_argument("symbol")
    r.add_argument("--project")
    r.add_argument("--rf", type=float)
    r.add_argument("--peers")
    r.add_argument("--question")
    r.add_argument("--horizon", default=None)
    r.add_argument("--debate-rounds", type=int, default=None)
    r.add_argument("--risk-rounds", type=int, default=None)
    b = sub.add_parser("report", help="rebuild the report of a run")
    b.add_argument("run_id")
    b.add_argument("--draft", action="store_true")
    c = sub.add_parser("resume", help="continue an interrupted run in this process")
    c.add_argument("run_id")
    a = p.parse_args(argv)

    if a.cmd == "serve":
        import uvicorn

        from .config import settings
        s = settings()["server"]
        print(f"Research Desk on http://127.0.0.1:{s['port']}")
        uvicorn.run("desk.server:app", host="127.0.0.1", port=int(s["port"]), log_level="warning")
    elif a.cmd == "token":
        from .config import TOKEN_FILE, api_token
        api_token()
        print(TOKEN_FILE)
    elif a.cmd == "migrate":
        from .projects import migrate
        print(f"已迁移 {migrate()} 个运行")
    elif a.cmd == "clone":
        from .projects import clone
        from .store import Run
        print(clone(Run(a.run_id), a.project).id)
    elif a.cmd == "providers":
        from .providers import registry
        for prov in registry().values():
            print(json.dumps(prov.describe(), ensure_ascii=False))
    elif a.cmd == "run":
        from datetime import date

        from .pipeline import run_pipeline
        from .store import Run
        spec = {"symbol": a.symbol.upper(), "date": date.today().isoformat(), "horizon": a.horizon,
                "debate_rounds": a.debate_rounds, "risk_rounds": a.risk_rounds}
        if a.rf is not None:
            spec["rf"] = a.rf
        if a.peers:
            spec["peers"] = [x.strip() for x in a.peers.split(",") if x.strip()]
        if a.question:
            spec["question"] = a.question
        run = Run.create({k: v for k, v in spec.items() if v is not None}, "auto", "cli", a.project)
        print(f"run {run.id}  ->  {run.dir}", flush=True)
        run_pipeline(run.id)
        print(json.dumps({k: run.state().get(k) for k in ("status", "error", "result", "report")}, ensure_ascii=False, indent=1))
    elif a.cmd == "resume":
        from .projects import migrate
        from .pipeline import reverify, run_pipeline
        migrate()
        from .store import Run
        run = Run(a.run_id)

        def fn(st):
            st.update(cancel=False, error=None)
            for v in st["stages"].values():
                if v["status"] in ("running", "failed", "paused"):
                    v["status"] = "pending"
        run.update(fn)
        (reverify if run.state().get("operation") == "reverify" else run_pipeline)(a.run_id)
        print(json.dumps({k: run.state().get(k) for k in ("status", "error", "report")}, ensure_ascii=False, indent=1))
    elif a.cmd == "report":
        from .report.build import build_report
        from .store import Run
        print(json.dumps(build_report(Run(a.run_id), final=not a.draft), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
