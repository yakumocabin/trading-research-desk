"""SVG figures for the report, generalised from the 600036 report's charts.py.

Same palette, marks and rules (dataviz reference palette; grey for context; dashed reference lines;
the status red only with an icon and a label; text in the text inks). Data now comes from the run.
"""
from __future__ import annotations

import html
import math
from datetime import date, timedelta

INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SURF, PLANE = "#ffffff", "#f4f4f4"
S1, S2, S3 = "#257de0", "#f47230", "#00b894"
GRAY, GRAY_FILL = "#9c9c9c", "#e3e3e3"
B100, B150, B250, B500, B600 = "#cce3fd", "#b6d5f8", "#84b9f3", "#2370cd", "#1757ac"
CRIT, GOOD = "#dc3c3d", "#0aac23"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def scale(d0, d1, r0, r1):
    k = (r1 - r0) / ((d1 - d0) or 1)
    return lambda v: r0 + (v - d0) * k


def ymd(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def tw(s: str, size: float) -> float:
    w = 0.0
    for ch in str(s):
        if ord(ch) >= 0x2E80 or ch in "，。：；（）、“”—…→←":
            w += size
        elif ch in "il.,:;|!' ()·":
            w += size * 0.3
        else:
            w += size * 0.56
    return w


def fit_lines(s: str, size: float, width: float, max_lines: int = 2) -> list[str]:
    """Break s into at most max_lines lines no wider than width; the last line ends in … when text is cut."""
    lines, cur = [], ""
    for ch in str(s or ""):
        if cur and tw(cur + ch, size) > width:
            lines.append(cur)
            cur = ""
            if len(lines) == max_lines:
                break
        cur += ch
    else:
        return lines + [cur] if cur else lines
    last = lines[-1]
    while last and tw(last + "…", size) > width:
        last = last[:-1]
    lines[-1] = last + "…"
    return lines


def stack(want: list[float], heights: list[float], lo: float, hi: float, gap: float = 3) -> list[float]:
    """Top edges for label blocks, in order and near `want`, that do not overlap and stay within [lo, hi]."""
    tops: list[float] = []
    for w, h in zip(want, heights):
        tops.append(max(w, lo, tops[-1] + heights[len(tops) - 1] + gap if tops else lo))
    nxt = hi
    for i in range(len(tops) - 1, -1, -1):
        tops[i] = min(tops[i], nxt - heights[i])
        nxt = tops[i] - gap
    return tops


def nice_step(span: float, target: int = 8) -> float:
    raw = span / max(target, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def fmt(v: float) -> str:
    if v is None:
        return ""
    a = abs(v)
    return f"{v:,.0f}" if a >= 1000 else f"{v:.1f}" if a >= 100 else f"{v:.2f}"


def strip_marks(s: str) -> str:
    import re
    return re.sub(r"\[(S\d+(?:\s*[,，、]\s*S\d+)*|计算|推断)\]", "", str(s or ""))


class Svg:
    def __init__(self, w: float, h: float, label: str):
        self.w, self.h, self.label, self.out = w, h, label, []

    def add(self, s: str):
        self.out.append(s)

    def line(self, x1, y1, x2, y2, stroke=GRID, sw=1.0, dash=None, cap="butt", opacity=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        extra += f' opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                 f'stroke-width="{sw}" stroke-linecap="{cap}"{extra}/>')

    def rect(self, x, y, w, h, fill, rx=0, opacity=None, stroke=None):
        op = f' fill-opacity="{opacity}"' if opacity is not None else ""
        op += f' stroke="{stroke}" stroke-width="1"' if stroke else ""
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" rx="{rx}" fill="{fill}"{op}/>')

    def path(self, d, fill="none", stroke="none", sw=2.0, dash=None, opacity=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        extra += f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
                 f'stroke-linejoin="round" stroke-linecap="round"{extra}/>')

    def polyline(self, pts, stroke, sw=2.0, dash=None):
        if len(pts) < 2:
            return
        self.path("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts), stroke=stroke, sw=sw, dash=dash)

    def dot(self, x, y, r, fill, hollow=False, ring=SURF):
        self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r + 2:.1f}" fill="{ring}"/>')
        if hollow:
            self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r - 0.8:.1f}" fill="{SURF}" stroke="{fill}" stroke-width="1.8"/>')
        else:
            self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{fill}"/>')

    def text(self, x, y, s, size=10.0, fill=INK2, anchor="start", weight=None, halo=None):
        s = strip_marks(s)
        w = f' font-weight="{weight}"' if weight else ""
        if halo:
            width = tw(str(s), size) * (1.05 if weight else 1.0)
            x0 = x - (width / 2 if anchor == "middle" else width if anchor == "end" else 0)
            self.rect(x0 - 2, y - size * 0.88, width + 4, size * 1.16, PLANE if halo == "plane" else SURF, rx=2)
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{w}>{esc(s)}</text>')

    def warn_icon(self, cx, cy):
        self.path(f"M{cx:.1f},{cy - 5.2:.1f} L{cx + 5.6:.1f},{cy + 4.4:.1f} L{cx - 5.6:.1f},{cy + 4.4:.1f} Z", fill=CRIT)
        self.rect(cx - 0.7, cy - 2.4, 1.4, 3.6, SURF)
        self.rect(cx - 0.7, cy + 1.9, 1.4, 1.3, SURF)

    def line_key(self, x, y, color, dash=None, sw=2.0):
        self.line(x, y, x + 16, y, color, sw, dash, cap="round")

    def svg(self) -> str:
        return (f'<svg class="chart" viewBox="0 0 {self.w} {self.h}" width="100%" role="img" '
                f'aria-label="{esc(self.label)}" xmlns="http://www.w3.org/2000/svg">' + "".join(self.out) + "</svg>")


def legend(s: Svg, x, y, items, size=9.5):
    for kind, col, txt in items:
        if kind == "dot":
            s.dot(x + 5, y - 3.5, 4, col)
            x += 14
        elif kind == "hollow":
            s.dot(x + 5, y - 3.5, 4, col, hollow=True)
            x += 14
        elif kind == "line":
            s.line_key(x, y - 3.5, col)
            x += 22
        elif kind == "dash":
            s.line(x, y - 3.5, x + 18, y - 3.5, col, 1.5, "6 4")
            x += 24
        elif kind == "band":
            s.rect(x, y - 9.5, 14, 12, col, opacity=0.13)
            x += 19
        elif kind == "zone":
            s.rect(x, y - 9.5, 26, 12, CRIT, opacity=0.10)
            s.warn_icon(x + 13, y - 3.5)
            x += 31
        s.text(x, y, txt, size, INK2)
        x += tw(txt, size) + 16
    return x


def swatch(kind: str) -> str:
    s = Svg(34, 16, "")
    if kind == "blue":
        s.dot(17, 8, 4.5, S1)
    elif kind == "gray":
        s.dot(17, 8, 4.5, GRAY)
    elif kind == "dash":
        s.line(2, 8, 32, 8, INK2, 1.5, "6 4")
    elif kind == "zone":
        s.rect(1, 1, 32, 14, CRIT, opacity=0.10)
        s.warn_icon(17, 8.5)
    elif kind == "plane":
        s.rect(1.5, 1.5, 31, 13, PLANE, stroke=AXIS)
    return s.svg()


# ------------------------------------------------------------------------------------------------
def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def fig_football(rows: list[dict], price: float, fair: tuple | None, unit: str = "元") -> str:
    """rows: method, sub, low, base, high, point, basis(bool). Values beyond 2x price go off the scale."""
    vals = []
    clean = []
    for r in rows:
        lo, b, hi, pt = (_num(r.get(k)) for k in ("low", "base", "high", "point"))
        pts = [v for v in (lo, b, hi, pt) if v is not None and v > 0]
        if not pts:
            continue
        clean.append(dict(r, low=lo, base=b, high=hi, point=pt))
        vals += pts
    if not clean:
        return ""
    cap = price * 2.0
    inscale = [v for v in vals if v <= cap] + [price] + ([v for v in fair if v] if fair else [])
    step = nice_step(max(inscale) - min(inscale), 8)
    lo_d = math.floor(min(inscale) * 0.94 / step) * step
    hi_d = math.ceil(max(inscale) * 1.04 / step) * step
    W, TOP, ROW = 660, 58, 33
    PX0, PX1 = 222, 636
    H = TOP + len(clean) * ROW + 26
    x = scale(lo_d, hi_d, PX0, PX1)
    bottom = TOP + len(clean) * ROW
    s = Svg(W, H, "估值区间：各方法的每股价值与现价")
    leg = [("dot", S1, "本报告公允价值依据"), ("dot", GRAY, "参照与敏感性"), ("dash", INK2, f"现价 {fmt(price)}")]
    if fair and fair[0] and fair[1]:
        leg.append(("band", S1, f"公允价值区 {fmt(fair[0])}–{fmt(fair[1])} {unit}"))
    legend(s, 0, 15, leg)
    v = lo_d
    while v <= hi_d + 1e-9:
        s.line(x(v), TOP - 8, x(v), bottom, GRID)
        s.text(x(v), bottom + 15, fmt(v) if step < 1 else f"{v:g}", 9.5, INK2, "middle")
        v += step
    s.line(PX0, bottom, PX1, bottom, AXIS)
    s.text(0, bottom + 15, f"每股价值（{unit}）", 9.5, INK2)
    if fair and fair[0] and fair[1]:
        s.rect(x(max(fair[0], lo_d)), TOP - 8, x(min(fair[1], hi_d)) - x(max(fair[0], lo_d)), bottom - TOP + 8, S1, opacity=0.13)

    def X(v):
        return x(min(max(v, lo_d), hi_d))
    for i, r in enumerate(clean):
        yc = TOP + i * ROW + ROW / 2
        s.text(0, yc - 1, r.get("method", ""), 11, INK, weight=600)
        s.text(0, yc + 13, r.get("sub", ""), 9.5, INK2)
        if r["low"] is not None and r["high"] is not None:
            fill = B150 if r.get("basis") else GRAY_FILL
            s.rect(X(r["low"]), yc - 4, X(r["high"]) - X(r["low"]), 8, fill, rx=4)
            if r["high"] > hi_d:
                s.path(f"M{PX1 + 1:.1f},{yc - 6:.1f} L{PX1 + 9:.1f},{yc:.1f} L{PX1 + 1:.1f},{yc + 6:.1f} Z", fill=GRAY)
    s.line(x(price), TOP - 12, x(price), bottom, INK2, 1.5, "6 4")
    s.text(x(price), TOP - 16, f"现价 {fmt(price)}", 10, INK, "middle", weight=600)
    for i, r in enumerate(clean):
        yc = TOP + i * ROW + ROW / 2
        col = S1 if r.get("basis") else GRAY
        marks = []
        if r["low"] is not None:
            marks.append((r["low"], "熊 " if r["base"] is not None else "", r["low"]))
        if r["base"] is not None:
            marks.append((r["base"], "基准 " if r["low"] is not None else "", r["base"]))
        if r["high"] is not None:
            marks.append((r["high"], "牛 " if r["base"] is not None else "", r["high"]))
        if r["point"] is not None:
            marks.append((r["point"], "", r["point"]))
        off = [m for m in marks if m[0] > hi_d]
        on = [m for m in marks if m[0] <= hi_d]
        ranged = len(on) > 1
        for v, pre, lab in on:
            s.dot(x(max(v, lo_d)), yc, 4.5, col)
            if ranged:
                s.text(x(max(v, lo_d)), yc - 9, f"{pre}{fmt(lab)}", 9.5, INK, "middle")
            else:
                s.text(x(max(v, lo_d)) + 9, yc + 3.5, fmt(lab), 9.5, INK)
        if off:
            s.text(PX1, yc - 9 if ranged else yc + 3.5, " · ".join(f"{p}{fmt(v)}" for v, p, _ in off) + "，超出刻度", 9.5, INK, "end")
    return s.svg()


def fig_price(dates, closes, levels: list[tuple], today: str, name: str, months_back: int = 6) -> str:
    """Close, 50/200-day averages, and the trade levels (price, label, sub) as dashed lines to the right."""
    if not dates:
        return ""
    sma = lambda n: [None if i + 1 < n else sum(closes[i + 1 - n:i + 1]) / n for i in range(len(closes))]  # noqa: E731
    s50, s200 = sma(50), sma(200)
    t = ymd(today)
    d0 = t - timedelta(days=int(months_back * 30.5))
    d1 = t + timedelta(days=45)
    pick = [(ymd(d), c, a, b) for d, c, a, b in zip(dates, closes, s50, s200) if ymd(d) >= d0 and ymd(d) <= t]
    if len(pick) < 5:
        return ""
    lv = [(float(p), str(n), str(sub)) for p, n, sub in levels if _num(p)]
    vals = [c for _, c, _, _ in pick] + [v for _, _, a, b in pick for v in (a, b) if v] + [p for p, _, _ in lv]
    step = nice_step(max(vals) - min(vals), 6)
    lo, hi = math.floor(min(vals) / step) * step, math.ceil(max(vals) / step) * step
    W, H, PX0, PX1, PY0, PY1 = 660, 318, 44, 548, 40, 282
    span = (d1 - d0).days

    def x(d):
        return PX0 + (d - d0).days / span * (PX1 - PX0)
    y = scale(lo, hi, PY1, PY0)
    s = Svg(W, H, f"{name}收盘价、50/200 日均线与交易价位")
    last = pick[-1][1]
    leg = [("line", S1, f"收盘价（前复权）{fmt(last)}")]
    if pick[-1][2]:
        leg.append(("line", S2, f"50 日均线 {fmt(pick[-1][2])}"))
    if pick[-1][3]:
        leg.append(("line", S3, f"200 日均线 {fmt(pick[-1][3])}"))
    if lv:
        leg.append(("dash", INK2, "挂单价与止损"))
    legend(s, 0, 14, leg)
    s.rect(x(t), PY0, PX1 - x(t), PY1 - PY0, PLANE)
    s.text(x(t) + 5, PY0 + 13, "未来", 9.5, INK2)
    v = lo
    while v <= hi + 1e-9:
        s.line(PX0, y(v), PX1, y(v), GRID)
        s.text(PX0 - 6, y(v) + 3.5, fmt(v) if step < 1 else f"{v:g}", 9.5, INK2, "end")
        v += step
    s.line(PX0, PY1, PX1, PY1, AXIS)
    m = date(d0.year, d0.month, 1)
    while m <= d1:
        if m >= d0:
            s.line(x(m), PY1, x(m), PY1 + 4, AXIS)
            s.text(x(m) + 2, PY1 + 16, f"{m.month}月" if m.year == t.year else f"{m:%Y-%m}", 9.5, INK2)
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    s.polyline([(x(d), y(b)) for d, _, _, b in pick if b], S3)
    s.polyline([(x(d), y(a)) for d, _, a, _ in pick if a], S2)
    s.polyline([(x(d), y(c)) for d, c, _, _ in pick], S1)
    low = min(pick, key=lambda r: r[1])
    high = max(pick, key=lambda r: r[1])
    s.dot(x(low[0]), y(low[1]), 3.5, S1)
    s.text(x(low[0]) + 8, y(low[1]) + 4, f"{low[0]:%m-%d} 低点 {fmt(low[1])}", 9.5, INK, halo=True)
    s.dot(x(high[0]), y(high[1]), 3.5, S1)
    s.text(x(high[0]), y(high[1]) - 9, f"{high[0]:%m-%d} 高点 {fmt(high[1])}", 9.5, INK, "middle", halo=True)
    s.dot(x(t), y(last), 3.5, S1)
    # Labels sit right of the plot (104 px): name on one line, note on up to two, fewer when crowded.
    lv.sort(key=lambda r: -r[0])
    LX, LW, LO, HI = PX1 + 6, W - PX1 - 8, PY0 - 8, H - 2
    for note_lines in (2, 1, 0):
        blocks = [(fit_lines(strip_marks(n), 10, LW / 1.05, 1),  # names are bold, about 5% wider
                   fit_lines(strip_marks(sub), 9, LW, note_lines) if note_lines else []) for _, n, sub in lv]
        heights = [13 + 12 * len(notes) for _, notes in blocks]
        if sum(heights) + 3 * (len(blocks) - 1) <= HI - LO:
            break
    tops = stack([y(p) - 6.5 for p, _, _ in lv], heights, LO, HI)
    for (p, n, _), (name, notes), top in zip(lv, blocks, tops):
        yy = y(p)
        s.line(x(t), yy, PX1, yy, CRIT if "止损" in n else INK2, 1.5, "6 4")
        s.text(LX, top + 10, name[0] if name else "", 10, INK, weight=600)
        for i, line in enumerate(notes):
            s.text(LX, top + 22 + 12 * i, line, 9, INK2)
    return s.svg()


def fig_indexed(a: tuple, b: tuple, start: str, name_a: str, name_b: str) -> str:
    """Two series rebased to 100 at start."""
    da, ca = a
    db, cb = b
    sa = [(ymd(d), c) for d, c in zip(da, ca) if d >= start]
    sb = [(ymd(d), c) for d, c in zip(db, cb) if d >= start]
    if len(sa) < 10 or len(sb) < 10:
        return ""
    ra = [(d, c / sa[0][1] * 100) for d, c in sa]
    rb = [(d, c / sb[0][1] * 100) for d, c in sb]
    vals = [v for _, v in ra + rb]
    step = nice_step(max(vals) - min(vals), 6)
    lo, hi = math.floor(min(vals) / step) * step, math.ceil(max(vals) / step) * step
    W, H, PX0, PX1, PY0, PY1 = 660, 268, 40, 560, 34, 236
    d0, d1 = ra[0][0], ra[-1][0]
    span = max((d1 - d0).days, 1)

    def x(d):
        return PX0 + (d - d0).days / span * (PX1 - PX0)
    y = scale(lo, hi, PY1, PY0)
    s = Svg(W, H, f"{name_a}与{name_b}，起点 = 100")
    legend(s, 0, 14, [("line", S1, name_a), ("line", GRAY, name_b), ("dash", INK2, "起点 100")])
    v = lo
    while v <= hi + 1e-9:
        s.line(PX0, y(v), PX1, y(v), GRID)
        s.text(PX0 - 6, y(v) + 3.5, f"{v:g}", 9.5, INK2, "end")
        v += step
    s.line(PX0, y(100), PX1, y(100), INK2, 1.2, "6 4")
    s.line(PX0, PY1, PX1, PY1, AXIS)
    m = date(d0.year, d0.month, 1)
    while m <= d1:
        if m >= d0:
            s.text(x(m), PY1 + 16, f"{m.month}月" if m.month != 1 else f"{m.year}", 9.5, INK2, "middle")
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    s.polyline([(x(d), y(v)) for d, v in rb], GRAY)
    s.polyline([(x(d), y(v)) for d, v in ra], S1)
    ea, eb = ra[-1][1], rb[-1][1]
    s.dot(x(d1), y(ea), 3.5, S1)
    s.dot(x(rb[-1][0]), y(eb), 3.5, GRAY)
    ya, yb = y(ea), y(eb)
    if abs(ya - yb) < 14:
        ya, yb = (ya - 7, yb + 7) if ya < yb else (ya + 7, yb - 7)
    s.text(PX1 + 8, ya + 3.5, f"{ea - 100:+.1f}%", 10, INK, weight=600)
    s.text(PX1 + 8, yb + 3.5, f"{eb - 100:+.1f}%", 10, INK2)
    return s.svg()


def fig_triggers(rows: list[dict]) -> str:
    good = []
    for r in rows:
        now, line = _num(r.get("now")), _num(r.get("line"))
        if now is None or line is None:
            continue
        lo, hi = _num(r.get("lo")), _num(r.get("hi"))
        pool = [v for v in (now, line, _num(r.get("prior")), _num(r.get("up"))) if v is not None]
        if lo is None or hi is None or lo >= hi or min(pool) < lo or max(pool) > hi:
            span = (max(pool) - min(pool)) or abs(now) * 0.2 or 1
            lo, hi = min(pool) - span * 0.35, max(pool) + span * 0.35
        good.append(dict(r, now=now, line=line, lo=lo, hi=hi))
    if not good:
        return ""
    W, TOP, ROW, TX0, TX1 = 660, 30, 56, 250, 636
    H = TOP + ROW * len(good) + 2
    s = Svg(W, H, "评级触发条件：当前值与触发线")
    legend(s, 0, 14, [("dot", S1, "当前值"), ("hollow", GRAY, "对比值"), ("dash", INK2, "触发线"),
                      ("zone", CRIT, "进入即触发"), ("dash", GOOD, "上调条件")])
    for i, r in enumerate(good):
        y0 = TOP + i * ROW
        s.line(0, y0, W, y0, GRID)
        yc = y0 + 27
        s.text(0, y0 + 17, r.get("name", ""), 11.5, INK, weight=600)
        s.text(0, y0 + 32, str(r.get("desc", ""))[:26], 9.5, INK2)
        s.text(0, y0 + 47, str(r.get("gap", ""))[:26], 9.5, INK, weight=600)
        x = scale(r["lo"], r["hi"], TX0, TX1)
        side = r.get("side", "high")
        za, zb = (x(r["line"]), TX1) if side == "high" else (TX0, x(r["line"]))
        s.rect(za, yc - 8, zb - za, 16, CRIT, opacity=0.10)
        s.line(TX0, yc, TX1, yc, AXIS)
        zl = r.get("zone_label") or "下调区"
        zw = tw(zl, 9.5) + 15
        zx = (za + zb) / 2 - zw / 2
        s.warn_icon(zx + 5.6, yc + 17.5)
        s.text(zx + 15, yc + 21, zl, 9.5, INK2)
        xl = x(r["line"])
        s.line(xl, yc - 15, xl, yc + 8, INK2, 1.5, "4 3")
        lab = r.get("line_label") or f"触发线 {fmt(r['line'])}"
        s.text(xl + 4 if side == "high" else xl - 4, yc - 12, lab, 9.5, INK, "start" if side == "high" else "end")
        if _num(r.get("up")) is not None:
            u = _num(r["up"])
            s.line(x(u), yc - 15, x(u), yc + 8, GOOD, 1.5, "4 3")
            s.text(x(u) + 4, yc - 12, r.get("up_label", ""), 9.5, INK, "start")
        if _num(r.get("prior")) is not None:
            pv = _num(r["prior"])
            s.dot(x(pv), yc, 4, GRAY, hollow=True)
            s.text(x(pv), yc + 21, r.get("prior_label", ""), 9.5, INK2, "middle")
        s.dot(x(r["now"]), yc, 5, S1)
        s.text(x(r["now"]), yc + 21, r.get("now_label") or fmt(r["now"]), 9.5, INK, "middle", weight=600)
    return s.svg()
