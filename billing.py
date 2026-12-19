"""Local usage estimates. All money is integer hundred-millionths of a yuan."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import urlsplit

from bank import Problem

BEIJING = timezone(timedelta(hours=8))
# https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
# Off-peak rates per token, in ledger units (hit, miss, output).
FLASH = (2, 100, 400)
RATES = {"deepseek-flash": FLASH, "deepseek-v4-flash": FLASH,
         "deepseek-v4-flash-vision-exp": FLASH, "deepseek-v4-pro": (15, 450, 1350)}
SEARCH = 500_000
# Published State Council holiday breaks. Weekends remain off-peak.
BREAKS = {
    2026: [(101, 103), (215, 223), (404, 406), (501, 505), (619, 621), (925, 927), (1001, 1007)],
    2027: [(101, 103), (205, 213), (403, 405), (501, 505), (609, 609), (915, 915), (1001, 1007)],
}


def now():
    return datetime.now(BEIJING)


def peak(at):
    t = at.astimezone(BEIJING)
    return (t.weekday() < 5 and (9 <= t.hour < 12 or 14 <= t.hour < 18)
            and not any(a <= t.month*100+t.day <= b for a, b in BREAKS.get(t.year, ())))


def count(n):
    if type(n) is not int or not 0 <= n <= 1_000_000_000:
        raise ValueError("Invalid token count")
    return n


def tokens(usage, protocol):
    """Normalize Chat, Responses, and Anthropic (whose input excludes cache reads)."""
    if "prompt_tokens" in usage:
        total = count(usage["prompt_tokens"])
        out = count(usage["completion_tokens"])
        cached = usage.get("prompt_cache_hit_tokens", (usage.get("prompt_tokens_details") or {}).get("cached_tokens"))
        if cached is None and "prompt_cache_miss_tokens" in usage:
            cached = total - count(usage["prompt_cache_miss_tokens"])
        details = usage.get("completion_tokens_details")
    else:
        total = count(usage["input_tokens"])
        out = count(usage["output_tokens"])
        details = usage.get("output_tokens_details")
        if protocol == "anthropic":
            cached = count(usage.get("cache_read_input_tokens", 0))
            total += cached + count(usage.get("cache_creation_input_tokens", 0))
        else:
            cached = (usage.get("input_tokens_details") or {}).get("cached_tokens")
    hit = count(cached if cached is not None else 0)
    thinking = (details or {}).get("reasoning_tokens")
    if hit > total or (thinking is not None and count(thinking) > out):
        raise ValueError("Inconsistent token counts")
    return hit, total-hit, out, thinking, cached is None


class Bill:
    """One question, possibly including several model calls and a review."""
    def __init__(self, cfg, at=None):
        self.at = at or now()
        self.official = urlsplit(cfg["base"]).hostname == "api.deepseek.com"
        self.protocol = cfg["protocol"]
        self.parts = []
        self.answer_id = None

    def record(self, kind, data, at, override=None):
        if kind == "tool":
            provider = data["provider"]
            if provider == "Python":
                return
            result = data["result"]
            success = bool(result) and not result.startswith("Error:") and result != "[]"
            fee = SEARCH * success if provider == "deepseek" else None
            self.parts.append(dict(kind="search", provider=provider, fee=fee, success=success))
        elif kind in ("model", "review"):
            model = data["model"]
            part = dict(kind=kind, model=model if model in RATES else "其他模型", fee=None, peak=peak(at))
            self.parts.append(part)
            try:
                protocol = override["protocol"] if override else self.protocol
                hit, miss, out, thinking, assumed = tokens(data["usage"], protocol)
            except (TypeError, KeyError, AttributeError, ValueError):
                return
            part.update(hit=hit, miss=miss, out=out, thinking=thinking, assumed=assumed)
            official = urlsplit(override["base"]).hostname == "api.deepseek.com" if override else self.official
            if official and model in RATES:
                h, m, o = RATES[model]
                factor = 2 if part["peak"] else 1
                part.update(input_fee=(h*hit+m*miss)*factor, thinking_fee=o*(thinking or 0)*factor,
                            fee=(h*hit+m*miss+o*out)*factor)


class Ledger:
    def __init__(self, cache):
        self.connect = cache.connect
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY, stamp TEXT NOT NULL, answer_id INTEGER, source TEXT,
                fee INTEGER, input_fee INTEGER, thinking_fee INTEGER, search_fee INTEGER,
                saved INTEGER, partial INTEGER, parts TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS bills_time ON bills(stamp)")
            db.execute("CREATE INDEX IF NOT EXISTS bills_answer ON bills(answer_id,source,id)")

    def save(self, bill, source):
        parts = bill.parts
        fee = sum(p["fee"] or 0 for p in parts)
        partial = source == "error" or any(p["fee"] is None for p in parts)
        if source == "model" and not parts:
            partial = True
        saved = None
        with closing(self.connect()) as db:
            if source == "cache":
                row = db.execute("""SELECT fee,partial FROM bills
                    WHERE answer_id=? AND source='model' ORDER BY id DESC LIMIT 1""",
                    (bill.answer_id,)).fetchone()
                if row and not row["partial"]:
                    saved = row["fee"]
            db.execute("""INSERT INTO bills(stamp,answer_id,source,fee,input_fee,thinking_fee,
                        search_fee,saved,partial,parts) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                       (bill.at.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S"), bill.answer_id, source,
                        fee, sum(p.get("input_fee", 0) for p in parts),
                        sum(p.get("thinking_fee", 0) for p in parts),
                        sum(p["fee"] or 0 for p in parts if p["kind"] == "search"),
                        saved, partial, json.dumps(parts, ensure_ascii=False, separators=(",", ":"))))
        return {"fee": fee, "partial": partial, "saved": saved}

    def report(self, days, page):
        if days not in (0, 1, 7, 30) or not 1 <= page <= 1_000_000:
            raise Problem("无效的费用统计范围或页码")
        at = now()
        today = at.date()
        start = (today - timedelta(days=days-1)).isoformat() if days else ""
        with closing(self.connect()) as db:
            totals = dict(db.execute("""SELECT count(*) AS requests,
                total(source='cache') AS hits, total(source='error') AS errors,
                total(partial) AS partial, count(saved) AS matched,
                coalesce(sum(saved),0) AS saved, coalesce(sum(fee),0) AS fee,
                coalesce(sum(input_fee),0) AS input_fee, coalesce(sum(thinking_fee),0) AS thinking_fee,
                coalesce(sum(search_fee),0) AS search_fee,
                coalesce(sum(CASE WHEN stamp>=? THEN fee ELSE 0 END),0) AS today
                FROM bills WHERE stamp>=?""", (today.isoformat(), start)).fetchone())
            rows = db.execute("""SELECT b.*,substr(a.title,1,100) AS title FROM bills b
                LEFT JOIN answers a ON a.id=b.answer_id WHERE b.stamp>=?
                ORDER BY b.stamp DESC,b.id DESC LIMIT 15 OFFSET ?""", (start,(page-1)*15))
            items = [dict(row, parts=json.loads(row["parts"])) for row in rows]
            daily = {r[0]: r[1] for r in db.execute("""SELECT substr(stamp,1,10),sum(fee)
                FROM bills WHERE stamp>=? GROUP BY 1""", ((today-timedelta(days=6)).isoformat(),))}
        week = [(today-timedelta(days=i)).isoformat() for i in reversed(range(7))]
        return dict(totals=totals, items=items, peak=peak(at), today=today.isoformat(),
                    week=[{"date": d, "fee": daily.get(d, 0)} for d in week])
