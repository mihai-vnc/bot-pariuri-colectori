"""Colectare cote Unibet (cornere, cartonașe) -> Supabase, ca reper pentru cotele Superbet.

Deschide pagina fiecărei ligi, potrivește meciurile cu cele programate din baza de date și citește cotele
doar pentru acestea. Notează la fiecare rulare ce ligi au dat meciuri.

  python -m jobs.unibet_colectare --zile 3
  python -m jobs.unibet_colectare --proba --ligi premier-league --limita 3 --iesire proba_unibet.json
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from dataclasses import asdict

from collectors.superbet import match_event
from collectors.unibet import UNIBET_LEAGUES, UnibetBrowser
from jobs.superbet_colectare import summarize

SOURCE = "unibet"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Colectare cote Unibet")
    p.add_argument("--zile", type=int, default=3)
    p.add_argument("--ligi", default="toate", help="coduri separate prin virgulă (ex. premier-league,laliga)")
    p.add_argument("--limita", type=int, default=0, help="maxim meciuri citite pe ligă în probă (0 = toate)")
    p.add_argument("--proba", action="store_true", help="nu scrie în baza de date")
    p.add_argument("--iesire")
    return p.parse_args(argv)


def run_status(stats: dict) -> str:
    if stats["erori"] == 0:
        return "ok"
    return "esuat" if stats["cu_cote"] == 0 else "partial"


def main(argv=None) -> int:
    args = parse_args(argv)
    log = lambda s: print(s, flush=True)  # noqa: E731
    if args.proba:
        from db.store import DryRunStore
        store = DryRunStore()
    else:
        from db.store import SupabaseStore
        store = SupabaseStore()
    codes = list(UNIBET_LEAGUES) if args.ligi == "toate" else [c.strip() for c in args.ligi.split(",")]
    bad = [c for c in codes if c not in UNIBET_LEAGUES]
    if bad:
        raise SystemExit(f"Ligă necunoscută: {bad}. Variante: {', '.join(UNIBET_LEAGUES)}")

    run_id = store.start_run("unibet_cote", {"ligi": codes, "zile": args.zile})
    stats = {"acoperire": {}, "meciuri_in_baza": 0, "cu_cote": 0, "erori": 0}
    citit, fatal = [], None
    try:
        matches = [] if args.proba else store.upcoming_matches(args.zile, SOURCE)
        stats["meciuri_in_baza"] = len(matches)
        with UnibetBrowser(log=log) as ub:
            for code in codes:
                paths = UNIBET_LEAGUES[code]
                cov = {"evenimente": 0, "cu_cote": 0}
                try:
                    events = ub.list_events(paths)
                    cov["evenimente"] = len(events)
                    todo = []
                    for ev in events:
                        if args.proba:
                            todo.append((ev, None))
                        elif (m := match_event(ev, matches)) is not None:
                            todo.append((ev, m))
                    if args.proba and args.limita:
                        todo = todo[:args.limita]
                    for ev, match in todo:
                        rows = ub.event_odds(ev, paths[1])
                        if not rows:
                            continue
                        if match is not None:
                            store.save_bookmaker_event(SOURCE, ev, match)
                            store.save_odds(SOURCE, match["id"], rows, run_id or None)
                        cov["cu_cote"] += 1
                        stats["cu_cote"] += 1
                        citit.append({"eveniment": ev.name, "start": ev.kickoff.isoformat(),
                                      "piete": summarize(rows), "cote": [asdict(r) for r in rows]})
                        log(f"  {code}: {ev.name}: {len(rows)} cote {summarize(rows)}")
                except Exception as e:
                    cov["eroare"] = str(e)[:200]
                    stats["erori"] += 1
                    traceback.print_exc()
                stats["acoperire"][code] = cov
                log(f"[{code}] evenimente={cov['evenimente']} cu_cote={cov['cu_cote']}")
    except Exception as e:
        fatal = str(e)[:500]
        stats["erori"] += 1
        traceback.print_exc()

    status = "esuat" if fatal else run_status(stats)
    store.finish_run(run_id, status, {**stats, "eroare": fatal})
    if fatal:
        store.alert(run_id, "eroare", f"Unibet: citirea cotelor a eșuat ({fatal[:200]})")
    empty = [c for c, v in stats["acoperire"].items() if not v.get("evenimente")]
    if empty:
        store.alert(run_id, "info", f"Unibet: nicio listă de meciuri pentru: {', '.join(empty)}")
    log(json.dumps({"status": status, **stats}, ensure_ascii=False, indent=2, default=str))
    if args.iesire:
        with open(args.iesire, "w", encoding="utf-8") as f:
            json.dump({"status": status, "stats": stats, "meciuri": citit}, f, ensure_ascii=False, indent=2)
    return 1 if status == "esuat" else 0


if __name__ == "__main__":
    sys.exit(main())
