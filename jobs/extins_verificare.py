"""Acoperirea colectării extinse: pe ligă și sezon, câte meciuri terminate au evenimente, formații, repriza 1, cote.
`python -m jobs.extins_verificare` (doar citire)."""
from __future__ import annotations

import os
import sys
from collections import defaultdict

from db.supabase import Supabase


def _tot(db: Supabase, table: str, params: dict):
    off = 0
    while True:
        rows = db.select(table, {**params, "limit": "1000", "offset": str(off)})
        yield from rows
        if len(rows) < 1000:
            return
        off += 1000


def main() -> int:
    db = Supabase()
    ligi = {l["id"]: (l["code"], l.get("kind")) for l in db.select("leagues", {"select": "id,code,kind"})}
    meciuri = {m["id"]: m for m in _tot(db, "matches", {
        "select": "id,league_id,season,details_collected_at,stats_complete", "status": "eq.terminat", "order": "id"})}
    cu = {k: set() for k in ("evenimente", "formatii", "repriza1", "cote")}
    for r in _tot(db, "match_events", {"select": "match_id,seq", "seq": "eq.0", "order": "match_id"}):
        cu["evenimente"].add(r["match_id"])
    for r in _tot(db, "match_lineups", {"select": "match_id", "role": "eq.titular", "is_home": "is.true", "order": "match_id"}):
        cu["formatii"].add(r["match_id"])
    for r in _tot(db, "match_team_stats", {"select": "match_id", "period": "eq.r1", "is_home": "is.true", "order": "match_id"}):
        cu["repriza1"].add(r["match_id"])
    for r in _tot(db, "match_ref_odds", {"select": "match_id", "market": "eq.1x2", "outcome": "eq.1", "order": "match_id"}):
        cu["cote"].add(r["match_id"])
    acc = defaultdict(lambda: defaultdict(int))
    for mid, m in meciuri.items():
        a = acc[(ligi.get(m["league_id"], ("?", None))[0], m["season"])]
        a["meciuri"] += 1
        a["citite"] += 1 if m["details_collected_at"] else 0
        for k, s in cu.items():
            a[k] += 1 if mid in s else 0
    L = ["| Ligă | Sezon | meciuri | citite extins | evenimente | formații | repriza 1 | cote 1X2 |", "|---|---|---|---|---|---|---|---|"]
    for (lg, sez), a in sorted(acc.items()):
        L.append(f"| {lg} | {sez} | {a['meciuri']} | {a['citite']} | {a['evenimente']} | {a['formatii']} | {a['repriza1']} | {a['cote']} |")
    txt = "\n".join(L)
    print(txt)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
