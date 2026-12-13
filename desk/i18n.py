"""The language of the desk's own words in the API: Chinese, or English when the browser asks for it.

The desk writes its statuses, messages, errors and event lines in Chinese. The UI sends its language with every call
(the X-Desk-Lang header); for "en", each JSON response is translated on its way out by DeskJSON, the error handler and
the event stream. Only what the desk itself writes is translated, sentence by sentence from i18n_en.py, and only under
the keys that carry interface text (KEYS). The values the UI compares (kinds, tags, severities, rulings, stances,
ratings) sit under other keys and stay as they are, and so does whatever a model wrote: no sentence of it is in the
table. Reports and model output stay Chinese."""
from __future__ import annotations

import re
from contextvars import ContextVar
from functools import lru_cache

from fastapi.responses import JSONResponse

from . import i18n_en

LANG: ContextVar[str] = ContextVar("desk_lang", default="zh")
MAX_LEN = 600  # longer strings are a model's text or a log, never one of the desk's sentences
DEPTH = 10     # how deep a template's parts are translated in turn (a list of ten reasons is ten levels)
# The keys whose strings (or lists of strings) are interface text. "source", "kind", "tag", "severity", "importance",
# "ruling", "stance", "rating", "horizon" and the like are values the UI compares or sends back: never translated.
KEYS = frozenset({"text", "title", "detail", "message", "status", "how_to_enable", "error", "reason", "warnings",
                  "name", "duty", "lane", "desc", "label", "note", "what", "install", "method", "holder_label",
                  "origin", "by", "model", "ruling_note", "hint", "plan"})
DEEP = frozenset({"effort_names"})  # every string inside
# Template parts that only ever hold one of the desk's own words (a position, a stage, a ruling...): a template
# applies only when such a part translates, so "{role} 完成" never half translates a model's "估值部分 完成".
CLOSED = frozenset({"role", "lead", "name", "stage", "step", "statement", "bench", "ruling", "verdict", "what"})
CJK = re.compile(r"[　-〿㐀-䶿一-鿿＀-￯]")
HAN = re.compile(r"[㐀-䶿一-鿿]")
_PART = re.compile(r"\{(\w+)\}")
_PUNCT = str.maketrans({"，": ", ", "、": ", ", "；": "; ", "：": ": ", "。": ". ", "（": " (", "）": ") ",
                        "「": '"', "」": '"', "“": '"', "”": '"'})


def pick(raw: str | bytes | None) -> str:
    """The language a header value asks for: "en" for English, otherwise Chinese."""
    if isinstance(raw, bytes):
        raw = raw.decode("latin-1")
    return "en" if (raw or "").strip().lower().startswith("en") else "zh"


def lang() -> str:
    return LANG.get()


def _punct(s: str) -> str:
    """Chinese punctuation left in an English sentence (a list the desk joined, a part in brackets), made English."""
    s = re.sub(r" {2,}", " ", s.translate(_PUNCT))
    return re.sub(r" ([,;:.)])", r"\1", s.replace("( ", "(")).strip()


class _Template:
    __slots__ = ("rx", "en", "lead", "tail", "chunks", "strict", "weight")

    def __init__(self, zh: str, en):
        bits = _PART.split(zh)  # literal, name, literal, name, ..., literal
        literals = bits[0::2]
        self.rx = re.compile("".join(f"(?P<{b}>.+?)" if i % 2 else re.escape(b) for i, b in enumerate(bits)), re.S)
        self.en = en
        self.lead, self.tail = literals[0], literals[-1]
        self.chunks = [x for x in literals if x]
        # Only punctuation around the parts (a list, "name：why"): it applies only when every Chinese part translates,
        # so a model's sentence that happens to contain "：" or "、" is never half translated.
        self.strict = not HAN.search("".join(literals))
        self.weight = len("".join(literals))

    def fits(self, s: str) -> bool:
        return s.startswith(self.lead) and s.endswith(self.tail) and all(c in s for c in self.chunks)

    def render(self, parts: dict) -> str:
        if callable(self.en):
            return self.en(parts)
        return _PART.sub(lambda m: parts.get(m.group(1), m.group(0)), self.en)


def _build():
    exact, by_char, generic = {}, {}, []
    for zh, en in i18n_en.table().items():
        if _PART.search(zh):
            t = _Template(zh, en)
            (by_char.setdefault(t.lead[0], []) if t.lead else generic).append(t)
        else:
            exact[zh] = en
    for group in by_char.values():
        group.sort(key=lambda t: -t.weight)  # the most specific first
    # Lists and "name：why" first: they apply only when every part translates, and a list is the outermost shape.
    generic.sort(key=lambda t: (not t.strict, -t.weight))
    return exact, {**exact, **i18n_en.PARAMS}, by_char, generic


_EXACT, _PARAM, _BY_CHAR, _GENERIC = _build()


def _tr(s: str, depth: int, table: dict) -> tuple[str, bool]:
    """(English, True) when the desk wrote s, else (s, False)."""
    got = table.get(s)
    if got is not None:
        return got, True
    if depth > DEPTH or not HAN.search(s):
        return s, False
    for t in (*_BY_CHAR.get(s[0], ()), *_GENERIC):
        if not t.fits(s):
            continue
        m = t.rx.fullmatch(s)
        if not m:
            continue
        parts = {}
        for key, value in m.groupdict().items():
            out, hit = _tr(value, depth + 1, _PARAM)
            if not hit and HAN.search(value) and (t.strict or key in CLOSED):
                break  # a part that has to be the desk's own word is not: someone else wrote this
            parts[key] = out if HAN.search(out) else _punct(out)
        else:
            return t.render(parts), True
    return s, False


@lru_cache(maxsize=8192)
def tr(s: str) -> str:
    """One string in English, if the desk wrote it; otherwise as it is."""
    if len(s) > MAX_LEN or not CJK.search(s):
        return s
    out, hit = _tr(s, 0, _EXACT)
    for zh, en in i18n_en.FRAGMENTS.items():
        out = out.replace(zh, en)
    return _punct(out) if hit and not HAN.search(out) else out


def _said(d: dict) -> bool:
    """A message or a to-do a person or a model wrote: its text stays word for word, even "继续" or "研究"."""
    return d.get("kind") in ("user_msg", "chat") or d.get("role") == "user" or "done" in d


def _walk(value, mode: int):
    """mode 0: look for KEYS inside; 1: this value is interface text (and a list's items); 2: everything inside."""
    if isinstance(value, str):
        return tr(value) if mode else value
    if isinstance(value, list):
        return [_walk(x, mode) for x in value]
    if isinstance(value, dict):
        said = mode != 2 and _said(value)
        return {k: _walk(x, 0 if said and k == "text" else 2 if mode == 2 or k in DEEP else 1 if k in KEYS else 0)
                for k, x in value.items()}
    return value


def translate(content, language: str | None = None):
    """A JSON-ready value, with the desk's own words in the language asked for (default: this request's)."""
    if (language or LANG.get()) != "en":
        return content
    return _walk(content, 0)


class DeskJSON(JSONResponse):
    """The API's JSON response: translated for a request that asked for English."""

    def render(self, content) -> bytes:
        return super().render(translate(content))


class LangMiddleware:
    """Takes each request's language from the X-Desk-Lang header (pure ASGI, so the language is set for the whole
    request: the endpoint, its errors and its response)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        raw = next((v for k, v in scope.get("headers") or [] if k == b"x-desk-lang"), b"")
        token = LANG.set(pick(raw))
        try:
            await self.app(scope, receive, send)
        finally:
            LANG.reset(token)
