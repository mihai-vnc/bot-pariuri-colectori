"""Verificare istoric: câte meciuri au statistici complete pe ligă și sezon.

  python -m jobs.istoric_verificare            # tabel în consolă (+ GITHUB_STEP_SUMMARY dacă există)

Un meci „terminat” fără statistici complete e normal în mică măsură (ligi mici, meciuri vechi);
tabelul arată procentul, ca să vedem dacă o ligă sau un sezon e prea slab pentru model.
Cod de ieșire 1 dacă vreo combinație ligă/sezon are sub PRAG_ACOPERIRE statistici complete.
"""
from __future__ import annotations

import os
import sys
from collections import defaultdict

PRAG_ACOPERIRE = 0.90


def summarize(rows: list[dict], leagues: dict[int, str]) -> list[dict]:
    """rows: meciuri cu league_id, season, status, stats_complete, stats_collected_at."""
    acc: dict[tuple, dict] = defaultdict(lambda: {"total": 0, "terminate": 0, "complete": 0,
                                                   "necitite": 0, "alte": 0})
    for r in rows:
        a = acc[(leagues.get(r["league_id"], str(r["league_id"])), r["season"])]
        a["total"] += 1
        if r["status"] == "terminat":
            a["terminate"] += 1
            if r["stats_complete"]:
                a["complete"] += 1
            if not r.get("stats_collected_at"):
                a["necitite"] += 1
        elif r["status"] != "programat":
            a["alte"] += 1  # amânat / anulat / abandonat
    out = []
    for (liga, sezon), a in sorted(acc.items()):
        pct = a["complete"] / a["terminate"] if a["terminate"] else 0.0
        out.append({"liga": liga, "sezon": sezon, **a, "procent": pct})
    return out


def render(summary: list[dict]) -> str:
    lines = ["| Ligă | Sezon | Meciuri | Terminate | Statistici complete | % | Necitite | Amânate/anulate |",
             "|---|---|---:|---:|---:|---:|---:|---:|"]
    for s in summary:
        semn = "" if s["procent"] >= PRAG_ACOPERIRE else " ⚠️"
        lines.append(f"| {s['liga']} | {s['sezon']} | {s['total']} | {s['terminate']} | {s['complete']} |"
                     f" {s['procent']:.0%}{semn} | {s['necitite']} | {s['alte']} |")
    tot_t = sum(s["terminate"] for s in summary)
    tot_c = sum(s["complete"] for s in summary)
    lines.append(f"| **Total** | | {sum(s['total'] for s in summary)} | {tot_t} | {tot_c} |"
                 f" {(tot_c / tot_t if tot_t else 0):.0%} | {sum(s['necitite'] for s in summary)} | |")
    return "\n".join(lines)


def fetch_rows(db) -> tuple[list[dict], dict[int, str]]:
    leagues = {r["id"]: r["code"] for r in db.select("leagues", {"select": "id,code"})}
    rows, offset = [], 0
    while True:
        part = db.select("matches", {"select": "league_id,season,status,stats_complete,stats_collected_at",
                                     "order": "id", "limit": "1000", "offset": str(offset)})
        rows += part
        if len(part) < 1000:
            return rows, leagues
        offset += 1000


def main() -> int:
    from db.supabase import Supabase
    rows, leagues = fetch_rows(Supabase())
    summary = summarize(rows, leagues)
    text = render(summary)
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("## Istoric: acoperirea statisticilor\n\n" + text + "\n")
    return 1 if any(s["terminate"] and s["procent"] < PRAG_ACOPERIRE for s in summary) else 0


if __name__ == "__main__":
    sys.exit(main())
