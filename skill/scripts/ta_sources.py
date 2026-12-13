"""Data the v1 specialists read, from free sources, as text for the skill.

profile / estimates / statements: Yahoo Finance (US, HK, A-shares and more).
filings / filing text: SEC EDGAR (US 10-K, 10-Q, 20-F...), CNINFO (A-share periodic reports),
HKEXnews (HK annual and interim reports).
markets: a cross-asset overview from Yahoo (indices, yields, FX, commodities, US sector ETFs).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta

import requests

from ta_common import OUT_ROOT, fmt, info, line, market_of, num, price_series, yahoo_statement, yf

BROWSER_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"}
FILING_CACHE = OUT_ROOT / "_filings"
PART_CHARS = 12000


# ---- profile and estimates --------------------------------------------------------------

PROFILE_FIELDS = [
    ("longName", "Name"), ("sector", "Sector"), ("industry", "Industry"), ("country", "Country"),
    ("exchange", "Exchange"), ("currency", "Trading currency"), ("financialCurrency", "Reporting currency"),
    ("currentPrice", "Price"), ("marketCap", "Market cap"), ("enterpriseValue", "Enterprise value"),
    ("sharesOutstanding", "Shares outstanding"), ("impliedSharesOutstanding", "Implied shares (all classes)"),
    ("totalDebt", "Total debt"), ("totalCash", "Total cash"), ("beta", "Beta (Yahoo)"),
    ("trailingPE", "P/E (trailing)"), ("forwardPE", "P/E (forward)"), ("trailingPegRatio", "PEG"),
    ("priceToBook", "Price to book"), ("priceToSalesTrailing12Months", "Price to sales"),
    ("enterpriseToEbitda", "EV/EBITDA"), ("enterpriseToRevenue", "EV/Revenue"),
    ("trailingEps", "EPS (trailing)"), ("forwardEps", "EPS (forward)"),
    ("totalRevenue", "Revenue (TTM)"), ("revenueGrowth", "Revenue growth (yoy, latest q)"),
    ("earningsGrowth", "Earnings growth (yoy, latest q)"), ("grossMargins", "Gross margin"),
    ("operatingMargins", "Operating margin"), ("profitMargins", "Net margin"), ("ebitda", "EBITDA (TTM)"),
    ("freeCashflow", "Free cash flow (TTM, Yahoo)"), ("operatingCashflow", "Operating cash flow (TTM)"),
    ("returnOnEquity", "ROE"), ("returnOnAssets", "ROA"), ("debtToEquity", "Debt to equity (%)"),
    ("currentRatio", "Current ratio"), ("dividendYield", "Dividend yield (%)"), ("payoutRatio", "Payout ratio"),
    ("fiftyTwoWeekLow", "52-week low"), ("fiftyTwoWeekHigh", "52-week high"),
    ("fiftyDayAverage", "50-day average"), ("twoHundredDayAverage", "200-day average"),
    ("heldPercentInsiders", "Held by insiders"), ("heldPercentInstitutions", "Held by institutions"),
    ("targetMeanPrice", "Analyst target (mean)"), ("targetLowPrice", "Analyst target (low)"),
    ("targetHighPrice", "Analyst target (high)"), ("recommendationKey", "Consensus rating"),
    ("numberOfAnalystOpinions", "Analysts"),
]
_PCT = {"revenueGrowth", "earningsGrowth", "grossMargins", "operatingMargins", "profitMargins",
        "returnOnEquity", "returnOnAssets", "payoutRatio", "heldPercentInsiders", "heldPercentInstitutions"}
# Amounts in the trading currency and in the reporting currency (see ta_common.one_currency)
_TRADING = {"currentPrice", "marketCap", "enterpriseValue", "trailingEps", "forwardEps", "fiftyTwoWeekLow",
            "fiftyTwoWeekHigh", "fiftyDayAverage", "twoHundredDayAverage", "targetMeanPrice", "targetLowPrice",
            "targetHighPrice"}
_REPORTING = {"totalDebt", "totalCash", "totalRevenue", "ebitda", "freeCashflow", "operatingCashflow"}


def profile(symbol: str) -> str:
    i = info(symbol)
    if not i or i.get("_error") or (i.get("marketCap") is None and i.get("currentPrice") is None):
        return f"DATA_UNAVAILABLE: Yahoo has no profile for {symbol} ({i.get('_error', 'empty')}). Do not fabricate values."
    cur, fin = i.get("currency"), i.get("financialCurrency") or i.get("currency")
    rows = []
    for key, label in PROFILE_FIELDS:
        v = i.get(key)
        if v is None or v == "":
            continue
        if key in _TRADING and cur:
            label = f"{label}, {cur}"
        elif key in _REPORTING and fin:
            label = f"{label}, {fin}"
        if key in _PCT and isinstance(v, (int, float)):
            v = f"{v * 100:.2f}%"
        elif isinstance(v, (int, float)) and abs(v) >= 1e6:
            v = fmt(float(v))
        elif isinstance(v, float):
            v = f"{v:,.4g}"
        rows.append(f"| {label} | {v} |")
    notes = [
        f"Present-day values from Yahoo Finance as of {date.today().isoformat()} (no point-in-time history).",
    ]
    if cur and fin and fin != cur:
        notes.append(
            f"The stock trades in {cur} and reports in {fin}: price, market cap, enterprise value and per-share values "
            f"(EPS, book value) are in {cur}; revenue, EBITDA, cash flows, debt and cash are in {fin}. Convert a {fin} "
            f"amount before comparing it with the price or market cap (ta_value.py does this)."
        )
    if i.get("_currency_note"):
        notes.append(i["_currency_note"][0].upper() + i["_currency_note"][1:] + ".")
    summary = (i.get("longBusinessSummary") or "").strip()
    return (
        f"# Profile: {symbol}\n\n| Field | Value |\n|---|---|\n" + "\n".join(rows)
        + ("\n\n**Business:** " + summary if summary else "")
        + "\n\n" + "\n".join(f"- {n}" for n in notes)
    )


def _df_md(df, title: str, max_rows: int = 40) -> str:
    if df is None or getattr(df, "empty", True):
        return f"### {title}\n\n(not available)\n"
    try:
        return f"### {title}\n\n{df.head(max_rows).to_markdown()}\n"
    except Exception:
        return f"### {title}\n\n{df.head(max_rows).to_string()}\n"


def estimates(symbol: str) -> str:
    t = yf.Ticker(symbol)
    parts = [f"# Estimates and analyst views: {symbol} (Yahoo, as of {date.today().isoformat()})\n"]
    try:
        cal = t.calendar
        if cal:
            parts.append("### Calendar\n\n" + "\n".join(f"- {k}: {v}" for k, v in cal.items()) + "\n")
    except Exception:
        pass
    for attr, title in [
        ("analyst_price_targets", "Price targets"),
        ("recommendations_summary", "Ratings by month (0m = current)"),
        ("earnings_estimate", "EPS consensus"),
        ("revenue_estimate", "Revenue consensus"),
        ("eps_trend", "EPS estimate trend (revisions)"),
        ("growth_estimates", "Growth estimates"),
        ("earnings_history", "Recent quarters: EPS estimate vs actual (surprise)"),
    ]:
        try:
            v = getattr(t, attr)
        except Exception:
            v = None
        if isinstance(v, dict):
            parts.append(f"### {title}\n\n" + "\n".join(f"- {k}: {val}" for k, val in v.items()) + "\n")
        else:
            parts.append(_df_md(v, title))
    parts.append("Note: Yahoo's coverage of A-shares and some HK stocks is thin; a missing table is missing data, not zero.")
    cur, fin = info(symbol).get("currency"), info(symbol).get("financialCurrency")
    if cur and fin and cur != fin:
        parts.append(f"Note: price targets are in {cur}, the trading currency; the EPS and revenue estimates are in "
                     f"{fin}, the reporting currency (their currency column).")
    return "\n".join(parts)


# ---- full statements (Yahoo, every market) ---------------------------------------------

def statement_full(symbol: str, kind: str, freq: str = "annual", periods: int = 4, scale: float = 1e6) -> str:
    df = yahoo_statement(symbol, kind, freq)
    if df is None:
        return f"NO_DATA_AVAILABLE: Yahoo has no {freq} {kind} statement for {symbol}."
    df = df.iloc[:, :periods]
    cur = info(symbol).get("financialCurrency") or "reporting currency"
    df = df.dropna(how="all")
    out = (df / scale).round(2)
    out.columns = [c.strftime("%Y-%m-%d") for c in out.columns]
    return (
        f"# {kind.title()} statement, {freq}, {symbol} (Yahoo), {cur} millions\n\n"
        + out.to_csv(lineterminator="\n")
        + "\nNote: Yahoo's standardized lines; an empty cell is a line Yahoo did not report for that period."
    )


# ---- bars ---------------------------------------------------------------------------------

def bars(symbol: str, days: int, end: str | None) -> dict:
    return price_series(symbol, days, end)


# ---- markets overview -------------------------------------------------------------------

MARKETS = {
    "us": [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite"), ("^DJI", "Dow Jones"), ("^RUT", "Russell 2000"),
           ("^VIX", "VIX"), ("^IRX", "US 13-week bill yield %"), ("^FVX", "US 5-year yield %"),
           ("^TNX", "US 10-year yield %"), ("^TYX", "US 30-year yield %"), ("DX-Y.NYB", "US dollar index"),
           ("HYG", "High-yield bond ETF"), ("LQD", "IG corporate bond ETF")],
    "sectors": [("XLK", "Technology"), ("XLC", "Communication"), ("XLY", "Consumer discretionary"),
                ("XLP", "Consumer staples"), ("XLF", "Financials"), ("XLV", "Health care"), ("XLI", "Industrials"),
                ("XLE", "Energy"), ("XLB", "Materials"), ("XLU", "Utilities"), ("XLRE", "Real estate")],
    "cn": [("000001.SS", "上证指数"), ("399001.SZ", "深证成指"), ("510300.SS", "沪深300ETF"), ("159915.SZ", "创业板ETF"),
           ("510500.SS", "中证500ETF"), ("CNY=X", "USD/CNY")],
    "hk": [("^HSI", "恒生指数"), ("^HSCE", "恒生国企指数"), ("HKD=X", "USD/HKD")],
    "global": [("^STOXX50E", "Euro Stoxx 50"), ("^N225", "Nikkei 225"), ("GC=F", "Gold"), ("CL=F", "WTI crude"),
               ("HG=F", "Copper"), ("BTC-USD", "Bitcoin"), ("EURUSD=X", "EUR/USD"), ("JPY=X", "USD/JPY")],
}


def markets(groups: list[str], d: str | None) -> str:
    end = datetime.strptime(d, "%Y-%m-%d") if d else datetime.now()
    syms = [s for g in groups for s, _ in MARKETS[g]]
    data = yf.download(syms, start=(end - timedelta(days=400)).strftime("%Y-%m-%d"),
                       end=(end + timedelta(days=1)).strftime("%Y-%m-%d"), auto_adjust=True,
                       progress=False, group_by="ticker", threads=True)
    out = [f"# Markets overview as of {end:%Y-%m-%d} (Yahoo, daily closes)\n",
           "Yields (%) show changes in basis points; everything else in percent.\n"]
    for g in groups:
        out.append(f"\n## {g}\n\n| Instrument | Last | Date | 1 day | 1 month | YTD | 1 year | vs 200-day avg |\n|---|---:|---|---:|---:|---:|---:|---:|")
        for s, name in MARKETS[g]:
            try:
                c = data[s]["Close"].dropna()
            except Exception:
                c = None
            if c is None or c.empty:
                out.append(f"| {name} ({s}) | n/a | | | | | | |")
                continue
            last, ld = float(c.iloc[-1]), c.index[-1]
            def back(days):
                sub = c[c.index <= ld - timedelta(days=days)]
                return float(sub.iloc[-1]) if not sub.empty else None
            ytd_sub = c[c.index.year < ld.year]
            refs = {"1d": float(c.iloc[-2]) if len(c) > 1 else None, "1m": back(30),
                    "ytd": float(ytd_sub.iloc[-1]) if not ytd_sub.empty else None, "1y": back(365)}
            yld = "yield" in name
            def chg(ref):
                if ref is None or ref == 0:
                    return "n/a"
                return f"{(last - ref) * 100:+.0f}bp" if yld else f"{(last / ref - 1) * 100:+.2f}%"
            ma = float(c.iloc[-200:].mean()) if len(c) >= 200 else None
            vs = "n/a" if ma is None else (f"{(last - ma) * 100:+.0f}bp" if yld else f"{(last / ma - 1) * 100:+.1f}%")
            out.append(f"| {name} ({s}) | {last:,.2f} | {ld:%Y-%m-%d} | {chg(refs['1d'])} | {chg(refs['1m'])} | "
                       f"{chg(refs['ytd'])} | {chg(refs['1y'])} | {vs} |")
    out.append("\nNot available free: credit spreads, breakevens, central-bank calendars, China/HK government "
               "yields. Use news (`global-news`) and FRED (`macro`, needs FRED_API_KEY) for macro releases.")
    return "\n".join(out)


# ---- filings -------------------------------------------------------------------------------

def _sec():
    from tradingagents.dataflows.vendors import sec_edgar
    return sec_edgar


def filings(symbol: str, forms: list[str] | None, limit: int, start: str | None) -> str:
    m = market_of(symbol)
    if m == "us":
        return _sec_filings(symbol, forms or ["10-K", "10-Q", "20-F", "40-F", "6-K", "8-K"], limit)
    if m == "cn":
        return _cninfo_filings(symbol, limit, start)
    if m == "hk":
        return _hkex_filings(symbol, limit, start)
    return f"Filings are served for US, A-share (.SS/.SZ/.BJ) and Hong Kong (.HK) symbols only, not {symbol}."


def _sec_filings(symbol, forms, limit):
    sec = _sec()
    cik = sec.cik_for(symbol)
    if not cik:
        return f"NO_DATA_AVAILABLE: {symbol} is not an SEC filer."
    data = requests.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json",
                        headers={"User-Agent": sec._user_agent()}, timeout=30).json()
    r = data["filings"]["recent"]
    rows = []
    for i, form in enumerate(r["form"]):
        if form not in forms:
            continue
        acc = r["accessionNumber"][i]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{r['primaryDocument'][i]}"
        rows.append(f"| {form} | {r['reportDate'][i]} | {r['filingDate'][i]} | {acc} | {url} |")
        if len(rows) >= limit:
            break
    return (f"# SEC filings: {symbol} ({data.get('name')}, CIK {cik})\n\n| Form | Period | Filed | Accession | URL |\n"
            "|---|---|---|---|---|\n" + "\n".join(rows)
            + "\n\nRead one with: filing-text <URL> --section risk|mdna|business|index [--part N]")


def _cninfo_filings(symbol, limit, start):
    code = symbol.split(".")[0]
    s = requests.post("http://www.cninfo.com.cn/new/information/topSearch/query",
                      data={"keyWord": code, "maxNum": 5}, headers=BROWSER_UA, timeout=20).json()
    hit = next((x for x in s if x.get("code") == code), None)
    if not hit:
        return f"NO_DATA_AVAILABLE: CNINFO does not know {code}."
    column = "sse" if symbol.upper().endswith(".SS") else ("bj" if symbol.upper().endswith(".BJ") else "szse")
    since = start or (date.today() - timedelta(days=3 * 365)).isoformat()
    r = requests.post("http://www.cninfo.com.cn/new/hisAnnouncement/query", headers=BROWSER_UA, timeout=20, data={
        "stock": f"{code},{hit['orgId']}", "tabName": "fulltext", "pageSize": min(limit, 50), "pageNum": 1,
        "column": column, "category": "category_ndbg_szsh;category_bndbg_szsh;category_yjdbg_szsh;category_sjdbg_szsh",
        "seDate": f"{since}~{date.today().isoformat()}", "isHLtitle": "true", "plate": "", "searchkey": "",
        "secid": "", "sortName": "", "sortType": "", "trade": ""}).json()
    rows = []
    for a in r.get("announcements") or []:
        title = re.sub(r"<[^>]+>", "", a["announcementTitle"])
        when = datetime.fromtimestamp(a["announcementTime"] / 1000).strftime("%Y-%m-%d")
        rows.append(f"| {title} | {when} | http://static.cninfo.com.cn/{a['adjunctUrl']} |")
    return (f"# 定期报告 (CNINFO 巨潮资讯): {symbol} {hit.get('zwjc', '')}\n\n| 标题 | 披露日期 | PDF |\n|---|---|---|\n"
            + "\n".join(rows)
            + "\n\nRead one with: filing-text <PDF URL> --section mdna|risk|index [--part N]. Skip 摘要 (summary) files.")


def _hkex_filings(symbol, limit, start):
    code = symbol.split(".")[0].zfill(5)
    p = requests.get("https://www1.hkexnews.hk/search/prefix.do", headers=BROWSER_UA, timeout=20,
                     params={"callback": "callback", "lang": "EN", "type": "A", "name": code, "market": "SEHK"})
    m = re.search(r"callback\((.*)\)", p.text, re.S)
    info_ = json.loads(m.group(1)) if m else {}
    stock = next((x for x in info_.get("stockInfo", []) if x.get("code") == code), None)
    if not stock:
        return f"NO_DATA_AVAILABLE: HKEXnews does not know {code}."
    since = (start or (date.today() - timedelta(days=3 * 365)).isoformat()).replace("-", "")
    r = requests.get("https://www1.hkexnews.hk/search/titleSearchServlet.do", headers=BROWSER_UA, timeout=20, params={
        "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK", "stockId": stock["stockId"],
        "documentType": "-1", "fromDate": since, "toDate": date.today().strftime("%Y%m%d"), "title": "",
        "searchType": "1", "t1code": "40000", "t2Gcode": "-2", "t2code": "-2", "rowRange": str(min(limit, 100)),
        "lang": "E"}).json()
    rows = []
    for a in json.loads(r.get("result") or "[]"):
        rows.append(f"| {a['TITLE'][:90]} | {a['DATE_TIME'][:10]} | https://www1.hkexnews.hk{a['FILE_LINK']} |")
    return (f"# HKEXnews financial reports: {symbol} {stock.get('name', '')}\n\n| Title | Date | PDF |\n|---|---|---|\n"
            + "\n".join(rows) + "\n\nRead one with: filing-text <PDF URL> --section mdna|risk|index [--part N]")


# ---- filing text -------------------------------------------------------------------------

SECTIONS = {
    # (start patterns, end patterns); matched case-insensitively on the plain text.
    "risk": ([r"item\s*1a\.?\s*[\-–—:]?\s*risk\s+factors", r"principal\s+risks\s+and\s+uncertainties",
              r"risk\s+management", r"可能面[对臨临]的(主要)?风险", r"风险因素", r"重大风险提示"],
             [r"item\s*1b\.?", r"item\s*1c\.?", r"item\s*2\.?\s*[\-–—:]?\s*(properties|unregistered)",
              r"其他披露事项", r"公司治理", r"重要事项"]),
    "mdna": ([r"item\s*7\.?\s*[\-–—:]?\s*management.{0,3}s\s+discussion",
              r"item\s*2\.?\s*[\-–—:]?\s*management.{0,3}s\s+discussion",
              r"item\s*5\.?\s*[\-–—:]?\s*operating\s+and\s+financial\s+review",
              r"management\s+discussion\s+and\s+analysis", r"管理层讨论与分析", r"經營情況討論與分析", r"经营情况讨论与分析",
              r"管理層討論及分析"],
             [r"item\s*7a\.?", r"item\s*8\.?\s*[\-–—:]?\s*financial\s+statements",
              r"item\s*3\.?\s*[\-–—:]?\s*quantitative", r"item\s*6\.?\s*[\-–—:]?\s*directors",
              r"公司治理", r"第[四五六]节", r"corporate\s+governance\s+report", r"directors.{0,3}\s+report",
              r"report\s+of\s+the\s+directors"]),
    "business": ([r"item\s*1\.?\s*[\-–—:]?\s*business", r"item\s*4\.?\s*[\-–—:]?\s*information\s+on\s+the\s+company",
                  r"公司业务概要", r"报告期内公司所处行业情况", r"business\s+review"],
                 [r"item\s*1a\.?", r"item\s*4a\.?", r"管理层讨论与分析", r"financial\s+review"]),
}


def _fetch_text(url: str) -> str:
    FILING_CACHE.mkdir(parents=True, exist_ok=True)
    path = FILING_CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".txt")
    if path.exists():
        return path.read_text(encoding="utf-8")
    headers = {"User-Agent": _sec()._user_agent()} if "sec.gov" in url else BROWSER_UA
    resp = requests.get(url, headers=headers, timeout=120)
    resp.raise_for_status()
    body = resp.content
    if url.lower().endswith(".pdf") or body[:4] == b"%PDF":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(body))
        text = "\n".join(f"\n[page {i + 1}]\n" + (p.extract_text() or "") for i, p in enumerate(reader.pages))
    else:
        import warnings

        from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)  # inline XBRL filings
        soup = BeautifulSoup(body, "lxml")
        for tag in soup(["script", "style"]):
            tag.decompose()
        for hidden in soup.select('[style*="display:none"]'):
            hidden.decompose()
        text = soup.get_text("\n")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    path.write_text(text, encoding="utf-8")
    return text


def _spaced(pattern: str) -> str:
    """PDF text breaks lines mid-phrase in Chinese reports: allow whitespace between CJK characters."""
    return re.sub(r"(?<=[一-鿿\]\)])(?=[一-鿿\[\(])", r"\\s*", pattern)


def _section(text: str, key: str) -> tuple[str, str]:
    starts, ends = ([_spaced(p) for p in ps] for ps in SECTIONS[key])
    best = None
    for sp in starts:
        for m in re.finditer(sp, text, re.I):
            # A table-of-contents line ("管理层讨论与分析 ....... 8", "Item 7 ... 25") is not the section.
            if re.match(r"[^\n]{0,40}?(\.{4,}|…{2,}|\s\d{1,3}\s*\n)", text[m.end(): m.end() + 60]):
                continue
            tail = text[m.end():]
            end = len(tail)
            for ep in ends:
                e = re.search(ep, tail[40:], re.I)
                if e:
                    end = min(end, e.start() + 40)
            if best is None or end > best[1] - best[0]:  # the body, not the table-of-contents line
                best = (m.start(), m.end() + end)
        if best and best[1] - best[0] > 3000:
            break
    if not best:
        return "", f"section '{key}' not found; use --section index or --find"
    return text[best[0]:best[1]], f"section '{key}' at characters {best[0]:,}-{best[1]:,}"


def filing_text(url: str, section: str, part: int, find: str | None) -> str:
    try:
        text = _fetch_text(url)
    except Exception as e:
        return f"DATA_UNAVAILABLE: could not read {url} ({type(e).__name__}: {e})."
    head = f"# Filing text: {url}\n# {len(text):,} characters in all\n"
    if find:
        hits = [m.start() for m in re.finditer(re.escape(find), text, re.I)]
        if not hits:
            return head + f"\n'{find}' does not occur in this filing."
        blocks = [text[max(0, h - 1500): h + 2500] for h in hits[(part - 1) * 3: part * 3]]
        return head + f"# '{find}': {len(hits)} occurrences; showing {(part - 1) * 3 + 1}-{min(part * 3, len(hits))}\n\n" + \
            "\n\n----\n\n".join(blocks)
    if section == "index":
        body, where = text, "whole document"
    else:
        body, where = _section(text, section)
        if not body:
            return head + "\n" + where + "\n\nOpening of the document:\n\n" + text[:4000]
    total = max(1, -(-len(body) // PART_CHARS))
    part = max(1, min(part, total))
    chunk = body[(part - 1) * PART_CHARS: part * PART_CHARS]
    more = f"\n\n[continue: --part {part + 1} of {total}]" if part < total else "\n\n[end of section]"
    return head + f"# {where}; part {part} of {total}\n\n" + chunk + more
