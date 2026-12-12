"""Render a consistent snapshot in a cancellable subprocess, then publish the report."""
from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from . import config, procs
from .privacy import diagnostic
from .store import Run, replace_file


def build(run: Run, owner: str, final: bool) -> None:
    with tempfile.TemporaryDirectory(dir=run.dir) as tmp:
        snapshot = Path(tmp)
        with run.lock:
            procs.check(owner)
            for name in ("run.json", "sources.json", "claims.json"):
                shutil.copyfile(run.dir / name, snapshot / name)
            shutil.copytree(run.dir / "roles", snapshot / "roles")
            (snapshot / "ground").mkdir()
            for name in ("prices.json", "valuation_ri.json"):
                file = run.dir / "ground" / name
                if file.exists():
                    shutil.copyfile(file, snapshot / "ground" / name)
        args = [sys.executable, "-m", "desk.render", str(snapshot), run.id, "final" if final else "draft"]
        result = procs.run(args, owner=owner, timeout=600, cwd=config.ROOT)
        if result.returncode:
            raise RuntimeError("生成报告失败：" + diagnostic(result.stderr, 300))
        with run.lock:
            procs.check(owner)
            rendered = Run(run.id)
            rendered.dir = snapshot
            state = rendered.state()
            report = dict(state["report"])
            for file in (snapshot / "report").iterdir():
                if not (file.is_file() and file.suffix in (".json", ".html", ".pdf") and file.name != "_pass.pdf"):
                    continue
                target = run.dir / "report" / file.name
                try:
                    replace_file(file, target)
                except PermissionError:
                    if file.suffix != ".pdf":
                        raise
                    # A PDF viewer that keeps the old file open (Acrobat does) must not fail a finished run.
                    target = target.with_name(f"{file.stem}-{datetime.now():%H%M%S}.pdf")
                    replace_file(file, target)
                    report["pdf"] = str(target.relative_to(run.dir))
                    run.warn(f"报告 PDF 正被其他程序打开，新版本另存为 {target.name}")
            run.set(report=report)
            for warning in state["warnings"]:
                if warning not in run.state()["warnings"]:
                    run.warn(warning)


if __name__ == "__main__":
    from .report.build import build_report
    snapshot_run = Run(sys.argv[2])
    snapshot_run.dir = Path(sys.argv[1])
    build_report(snapshot_run, final=sys.argv[3] == "final")
