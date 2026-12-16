"""Alarm eşleşme denetimi (Ar-Ge raporu, canlı tutarlılık): sinyal, açılış, hedef ve çıkış kayıtları aynı kimlikle eşleşmeli.

Kural: en az 30 tamamlanmış (giriş + çıkış) kâğıt plan. Kimliği eksik, çift ya da eşleşmeyen kayıt varsa sonuç DURDUR:
yeni sürüm yayına alınmaz. Bu sayı kârlılık kanıtı değildir; yalnız kayıt güvenilirliğini sınar.

İki denetim yapılır:
  1) Her kaynak için plan bütünlüğü (tek giriş, tek çıkış, çıkıştan sonra olay yok, hedefler bir kez, geçici girişin açılışı).
  2) TradingView (tv / paper) ile Python motorunun (engine) aynı sembol, aynı sinyal mumu ve aynı yönde eşleşmesi.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

MIN_PLANS = 30
ORDER = {"entry": 0, "open": 1, "tp1": 2, "tp2": 3, "exit": 4}


def _plan_key(r: dict) -> tuple[str, str]:
    return (r.get("src", "?"), str(r.get("id", "")))


def check_plans(records: Iterable[dict], journal_start: int | None = None) -> dict:
    """Plan bütünlüğü. journal_start (sn): defter bu andan önce başlamış planların yarım kayıtları sorun sayılmaz."""
    plans: dict[tuple[str, str], list[dict]] = defaultdict(list)
    no_id = 0
    for r in records:
        if not r.get("id"):
            no_id += 1
            continue
        plans[_plan_key(r)].append(r)
    issues: list[dict] = []
    complete = defaultdict(int)
    open_plans = defaultdict(int)
    before = 0
    for (src, pid), evs in plans.items():
        evs.sort(key=lambda r: (r.get("time") or 0, ORDER.get(r.get("event"), 9)))
        kinds = [r.get("event") for r in evs]
        n = {k: kinds.count(k) for k in ORDER}
        pt = evs[0].get("plan_time")
        if n["entry"] == 0:
            if journal_start is not None and pt is not None and pt < journal_start * 1000:
                before += 1
                continue
            issues.append({"src": src, "id": pid, "issue": "girişi olmayan kayıt", "events": kinds})
            continue
        if len({r.get("time") for r in evs if r.get("event") == "entry"}) > 1:
            issues.append({"src": src, "id": pid, "issue": "çift giriş", "events": kinds})
        if n["exit"] > 1:
            issues.append({"src": src, "id": pid, "issue": "çift çıkış", "events": kinds})
        if n["open"] > 1:
            issues.append({"src": src, "id": pid, "issue": "çift açılış", "events": kinds})
        seen_tp: dict[str, int] = defaultdict(int)
        for r in evs:
            hits = [h for h in str(r.get("hits", "")).split(",") if h] or ([r["event"]] if r.get("event") in ("tp1", "tp2") else [])
            for h in hits:
                seen_tp[h] += 1
        for h, k in seen_tp.items():
            if k > 1:
                issues.append({"src": src, "id": pid, "issue": f"{h.upper()} iki kez", "events": kinds})
        if "exit" in kinds:
            after = kinds[kinds.index("exit") + 1:]
            if after:
                issues.append({"src": src, "id": pid, "issue": "çıkıştan sonra olay", "events": kinds})
        entry = next(r for r in evs if r.get("event") == "entry")
        if src in ("tv", "paper") and entry.get("stage") == "provisional" and n["open"] == 0 and n["exit"] > 0:
            issues.append({"src": src, "id": pid, "issue": "geçici girişin açılış kaydı yok", "events": kinds})
        if n["exit"]:
            complete[src] += 1
        else:
            open_plans[src] += 1
    return {"plans": len(plans), "complete": dict(complete), "open": dict(open_plans), "issues": issues,
            "records_without_id": no_id, "before_journal": before}


def match_sources(records: Iterable[dict], symbol_map: dict[str, str] | None = None) -> dict:
    """TradingView (tv / paper) planlarını motor planlarıyla sinyal mumu saati ve yönüne göre eşleştirir."""
    symbol_map = {k.upper(): v for k, v in (symbol_map or {}).items()}
    tv: dict[tuple, dict] = {}
    en: dict[tuple, dict] = {}
    exits: dict[tuple[str, str], str] = {}
    for r in records:
        if r.get("event") == "exit":
            exits[_plan_key(r)] = str(r.get("reason", ""))
    for r in records:
        if r.get("event") != "entry" or r.get("plan_time") is None:
            continue
        sym = str(r.get("symbol", "")).split(":")[-1].upper()
        if r.get("src") == "engine":
            key = (sym, int(r["plan_time"]), int(r.get("direction", 0)))
            en[key] = r
        elif r.get("src") in ("tv", "paper"):
            name = symbol_map.get(sym, sym).upper()
            key = (name, int(r["plan_time"]), int(r.get("direction", 0)))
            tv[key] = r
    if not tv or not en:
        return {"compared": False, "tv_plans": len(tv), "engine_plans": len(en)}
    # Yalnız iki kaynağın birlikte kayıt tuttuğu ortak zaman aralığı ve ortak semboller karşılaştırılır
    lo = max(min(k[1] for k in tv), min(k[1] for k in en))
    hi = min(max(k[1] for k in tv), max(k[1] for k in en))
    syms = {k[0] for k in tv} & {k[0] for k in en}
    tv_c = {k: v for k, v in tv.items() if lo <= k[1] <= hi and k[0] in syms}
    en_c = {k: v for k, v in en.items() if lo <= k[1] <= hi and k[0] in syms}
    matched = sorted(set(tv_c) & set(en_c))
    reason_diff = []
    for k in matched:
        a = exits.get(_plan_key(tv_c[k]))
        b = exits.get(_plan_key(en_c[k]))
        if a is not None and b is not None and a != b:
            reason_diff.append({"symbol": k[0], "plan_time": k[1], "dir": k[2], "tv": a, "engine": b})
    union = len(set(tv_c) | set(en_c))
    return {"compared": True, "symbols": sorted(syms), "window_ms": [lo, hi], "matched": len(matched),
            "tv_only": sorted(set(tv_c) - set(en_c)), "engine_only": sorted(set(en_c) - set(tv_c)),
            "match_rate": round(len(matched) / union, 3) if union else None, "exit_reason_diff": reason_diff}


def audit(records: list[dict], symbol_map: dict[str, str] | None = None, min_plans: int = MIN_PLANS) -> dict:
    start = min((r.get("ts", 0) for r in records), default=None)
    plans = check_plans(records, start)
    cross = match_sources(records, symbol_map)
    paper_done = sum(v for k, v in plans["complete"].items() if k in ("paper", "tv"))
    total_done = sum(plans["complete"].values())
    if plans["issues"] or plans["records_without_id"]:
        verdict = "DURDUR"
    elif max(paper_done, total_done) < min_plans:
        verdict = f"BEKLE ({max(paper_done, total_done)}/{min_plans} tamamlanmış plan)"
    else:
        verdict = "GEÇTİ"
    return {"verdict": verdict, "min_plans": min_plans, "plans": plans, "cross": cross}


def summary(rep: dict) -> str:
    p = rep["plans"]
    lines = [f"Alarm denetimi: {rep['verdict']}",
             f"Plan {p['plans']} • tamamlanan {p['complete']} • açık {p['open']} • defter öncesi {p['before_journal']}"]
    if p["records_without_id"]:
        lines.append(f"Kimliksiz kayıt: {p['records_without_id']}")
    for it in p["issues"][:10]:
        lines.append(f"✗ {it['src']} {it['id']}: {it['issue']} ({' → '.join(it['events'])})")
    c = rep["cross"]
    if c.get("compared"):
        lines.append(f"TradingView ↔ motor: eşleşen {c['matched']} • yalnız TV {len(c['tv_only'])} • yalnız motor "
                     f"{len(c['engine_only'])} • oran {c['match_rate']} • çıkış nedeni farklı {len(c['exit_reason_diff'])}")
    else:
        lines.append(f"TradingView ↔ motor karşılaştırması yok (TV {c.get('tv_plans', 0)}, motor {c.get('engine_plans', 0)} plan)")
    return "\n".join(lines)
