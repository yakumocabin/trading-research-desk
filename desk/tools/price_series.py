"""Daily adjusted closes for a symbol and its benchmark (run with the TradingAgents venv).

usage: python price_series.py SKILL_SCRIPTS_DIR SYMBOL BENCH END_DATE OUT.json
Same call as the skill's PDF build: ta_common.price_series (Yahoo adjusted closes).
"""
import json
import sys

sys.path.insert(0, sys.argv[1])
from ta_common import price_series  # noqa: E402

sym, bench, end, out = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
data = {}
for s in (sym, bench):
    try:
        p = price_series(s, days=620, end=end)
        data[s] = {"dates": p["dates"], "close": p["values"]}
    except Exception as e:  # noqa: BLE001
        data[s] = {"error": f"{type(e).__name__}: {e}"}
with open(out, "w", encoding="utf-8") as fh:
    json.dump(data, fh)
print(f"saved {out}: " + ", ".join(f"{k} {len(v.get('dates', []))} days" for k, v in data.items()))
