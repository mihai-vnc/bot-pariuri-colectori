"""Colectare prețuri Pinnacle (cornere, cartonașe) -> Supabase, ca reper pentru cotele Superbet.

Deschide pagina fiecărei ligi, ia meciurile speciale „Corners” / „Bookings”, le potrivește cu meciurile programate
din baza de date și salvează cotele. Notează la fiecare rulare ce ligi sunt acoperite (Pinnacle nu are toate ligile).

  python -m jobs.pinnacle_colectare --zile 3
  python -m jobs.pinnacle_colectare --proba --ligi premier-league --iesire proba_pinnacle.json
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from dataclasses import asdict

from collectors.pinnacle import PINNACLE_LEAGUES, PinnacleBrowser, parse_special_events, parse_totals
from collectors.superbet import match_event
from jobs.superbet_colectare import summarize

SOURCE = "pinnacle"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Colectare prețuri Pinnacle")
    p.add_argument("--zile", type=int, default=3)
    p.add_argument("--ligi", default="toate", help="coduri separate prin virgulă (ex. premier-league,laliga)")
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
    codes = list(PINNACLE_LEAGUES) if args.ligi == "toate" else [c.strip() for c in args.ligi.split(",")]
    bad = [c for c in codes if c not in PINNACLE_LEAGUES]
    if bad:
        raise SystemExit(f"Ligă necunoscută: {bad}. Variante: {', '.join(PINNACLE_LEAGUES)}")

    run_id = store.start_run("pinnacle_cote", {"ligi": codes, "zile": args.zile})
    stats = {"acoperire": {}, "meciuri_in_baza": 0, "cu_cote": 0, "fara_potrivire": [], "erori": 0}
    citit, fatal = [], None
    try:
        matches = [] if args.proba else store.upcoming_matches(args.zile, SOURCE)
        stats["meciuri_in_baza"] = len(matches)
        with PinnacleBrowser(log=log) as pb:
            done = set()
            for code in codes:
                name = PINNACLE_LEAGUES[code]
                try:
                    ok = pb.load_league(name)
                except Exception as e:
                    stats["acoperire"][code] = {"pagina": False, "eroare": str(e)[:200]}
                    stats["erori"] += 1
                    continue
                specials = [s for s in parse_special_events(list(pb.matchups.values()))
                            if s["league"].startswith(name) and s["matchup_id"] not in done]
                cov = {"pagina": ok, "cornere": 0, "cartonase": 0}
                for s in specials:
                    done.add(s["matchup_id"])
                    rows = parse_totals(pb.markets, s["matchup_id"], s["market"])
                    if not rows:
                        continue
                    cov[s["market"]] += 1
                    match = match_event(s["event"], matches) if matches else None
                    if not args.proba and match is None:
                        stats["fara_potrivire"].append(s["event"].name)
                        continue
                    if match is not None:
                        store.save_bookmaker_event(SOURCE, s["event"], match)
                        store.save_odds(SOURCE, match["id"], rows, run_id or None)
                    stats["cu_cote"] += 1
                    citit.append({"eveniment": s["event"].name, "start": s["event"].kickoff.isoformat(),
                                  "piete": summarize(rows), "cote": [asdict(r) for r in rows]})
                    log(f"  {code}: {s['event'].name}: {len(rows)} cote {summarize(rows)}")
                stats["acoperire"][code] = cov
                log(f"[{code}] pagina={'da' if ok else 'NU'} cornere={cov['cornere']} cartonase={cov['cartonase']}")
                if not ok:
                    near = [n for n in pb.league_names if name.split(" - ")[-1].split()[0].lower() in n.lower()]
                    log(f"  nume apropiate în lista Pinnacle: {near[:8]}")
    except Exception as e:
        fatal = str(e)[:500]
        stats["erori"] += 1
        traceback.print_exc()

    status = "esuat" if fatal else run_status(stats)
    store.finish_run(run_id, status, {**stats, "eroare": fatal})
    if fatal:
        store.alert(run_id, "eroare", f"Pinnacle: citirea prețurilor a eșuat ({fatal[:200]})")
    uncovered = [c for c, v in stats["acoperire"].items() if not v.get("cornere") and not v.get("cartonase")]
    if uncovered:
        store.alert(run_id, "info", f"Pinnacle: fără cornere/cartonașe acum pentru: {', '.join(uncovered)}")
    log(json.dumps({"status": status, **stats}, ensure_ascii=False, indent=2, default=str))
    if args.iesire:
        with open(args.iesire, "w", encoding="utf-8") as f:
            json.dump({"status": status, "stats": stats, "meciuri": citit}, f, ensure_ascii=False, indent=2)
    return 1 if status == "esuat" else 0


if __name__ == "__main__":
    sys.exit(main())
