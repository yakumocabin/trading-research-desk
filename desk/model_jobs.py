"""Use the assigned position and eligible backups for a single side-job call."""
from __future__ import annotations

import json
from pathlib import Path

from . import engineer, org, outputs, procs, providers, roles
from .privacy import diagnostic, redact


def compact(value, limit: int = 4000) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)[:limit]


def ask(role: str, project: dict | None, prompt: str, owner: str, cwd: Path | None = None, *,
        started=None, compute: bool = False, reads=(), schema: str | None = None) -> tuple[dict, providers.Provider]:
    """schema: an outputs.SPECS key the answer is checked against; one repair request before the next source."""
    holder, backups, _ = org.assignment(role, project)
    effort = org.effort(role)
    reasons = []
    for name in [holder, *backups]:
        procs.check(owner)
        if not name:
            reasons.append(org.NOT_SET)
            continue
        provider = providers.registry().get(name)
        if provider is None:
            reasons.append(f"{name} 未配置")
            continue
        with procs.owned(owner):
            ok, reason = provider.available()
        if not ok:
            reasons.append(f"{name}：{reason} {provider.how_to_enable}")
            continue
        if started:
            started(provider)
        try:
            if compute and not provider.runs_code:  # another model writes the code; the desk runs it in the same sandbox
                answer = engineer.run(provider, redact(prompt), cwd, reads, owner, effort=effort)
            else:
                answer = provider.complete(redact(prompt), owner=owner, workdir=cwd, write=compute, reads=reads,
                                           effort=effort)
            procs.check(owner)
            if compute:
                result = {}
            elif schema:
                result, res = outputs.parse(schema, redact(answer))
                if res.fatal or res.retry:
                    again = provider.complete(redact(outputs.repair_prompt(schema, res, answer)), owner=owner, workdir=cwd,
                                              effort=effort)
                    procs.check(owner)
                    fixed, res2 = outputs.parse(schema, redact(again), final=True)
                    if not res2.fatal:
                        result = fixed
                    elif not res.fatal:
                        result, _ = outputs.parse(schema, redact(answer), final=True)
                    else:
                        raise ValueError("两次输出都不可用：" + outputs.summary(res2.fatal))
            else:
                result = roles.extract_json(redact(answer))
            if not isinstance(result, dict):
                raise ValueError("回复缺少 JSON 对象")
            return result, provider
        except (providers.ProviderError, ValueError) as exc:
            reasons.append(f"{name}：{diagnostic(str(exc), 300)} {provider.how_to_enable}")
    raise providers.ProviderError(org.POSITIONS[role]["name"] + "无法完成工作：" + "；".join(reasons))
