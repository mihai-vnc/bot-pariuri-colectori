"""Colectare cote Superbet -> Supabase.

Ia meciurile programate din baza de date (colectate de Flashscore, modul `program`), le potrivește cu
evenimentele Superbet după echipe și oră, apoi citește cotele la cornere, cartonașe, șuturi și șuturi pe poartă.

Exemple:
  python -m jobs.superbet_colectare --zile 3
  python -m jobs.superbet_colectare --proba --limita 3 --iesire proba_superbet.json   # fără baza de date

--proba nu are nevoie de chei: ia primele meciuri de fotbal din lista Superbet și arată ce cote s-au citit.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from dataclasses import asdict

from collectors.superbet import SuperbetBrowser, match_event, utc_now

SOURCE = "superbet"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Colectare cote Superbet")
    p.add_argument("--zile", type=int, default=3, help="câte zile înainte din program")
    p.add_argument("--limita", type=int, default=0, help="maxim meciuri citite (0 = toate)")
    p.add_argument("--proba", action="store_true", help="nu scrie în baza de date")
    p.add_argument("--iesire", help="fișier JSON cu ce s-a citit")
    return p.parse_args(argv)


def summarize(rows) -> dict:
    out: dict = {}
    for r in rows:
        out.setdefault(r.market, set()).add(r.line)
    return {m: sorted(lines) for m, lines in out.items()}


def run_status(stats: dict) -> str:
    if stats.get("erori", 0) == 0 and stats.get("fara_cote", 0) == 0:
        return "ok"
    return "esuat" if stats.get("cu_cote", 0) == 0 and stats.get("potrivite", 0) > 0 else "partial"


def main(argv=None) -> int:
    args = parse_args(argv)
    log = lambda s: print(s, flush=True)  # noqa: E731
    if args.proba:
        from db.store import DryRunStore
        store = DryRunStore()
    else:
        from db.store import SupabaseStore
        store = SupabaseStore()

    run_id = store.start_run("superbet_cote", {"zile": args.zile})
    stats = {"evenimente_superbet": 0, "meciuri_in_baza": 0, "potrivite": 0, "cu_cote": 0,
             "fara_cote": 0, "fara_eveniment": [], "erori": 0}
    citit: list[dict] = []
    fatal = None
    try:
        with SuperbetBrowser(log=log) as sb:
            events = sb.list_events()
            stats["evenimente_superbet"] = len(events)
            log(f"Superbet: {len(events)} meciuri de fotbal în listă")
            if not events:
                raise RuntimeError("lista de meciuri Superbet e goală")
            if args.proba:
                now = utc_now()
                todo = [(e, None) for e in events if e.kickoff > now]
                if args.limita:
                    todo = todo[: args.limita]
            else:
                matches = store.upcoming_matches(args.zile)
                stats["meciuri_in_baza"] = len(matches)
                todo, used = [], set()
                for m in matches:
                    cands = [e for e in events if e.event_id not in used and match_event(e, [m])]
                    ev = _best(cands, m)
                    if ev is None:
                        stats["fara_eveniment"].append(f"{m['home']} - {m['away']} {m['kickoff']:%d.%m %H:%M}")
                        continue
                    used.add(ev.event_id)
                    todo.append((ev, m))
                if args.limita:
                    todo = todo[: args.limita]
                stats["potrivite"] = len(todo)
            log(f"{len(todo)} meciuri de citit")
            for i, (ev, m) in enumerate(todo, 1):
                try:
                    rows = sb.event_odds(ev.event_id)
                    if not rows:
                        stats["fara_cote"] += 1
                        log(f"  {i}/{len(todo)} {ev.name}: nicio cotă la piețele cerute")
                        continue
                    stats["cu_cote"] += 1
                    if m is not None:
                        store.save_bookmaker_event(SOURCE, ev, m)
                        store.save_odds(SOURCE, m["id"], rows, run_id or None)
                    citit.append({"event": ev.name, "start": ev.kickoff.isoformat(),
                                  "piete": summarize(rows), "cote": [asdict(r) for r in rows]})
                    log(f"  {i}/{len(todo)} {ev.name}: {len(rows)} cote, piețe {summarize(rows)}")
                except Exception as e:  # un meci stricat nu oprește restul
                    stats["erori"] += 1
                    log(f"  {i}/{len(todo)} EROARE {ev.name}: {e}")
    except Exception as e:
        fatal = str(e)[:500]
        stats["erori"] += 1
        traceback.print_exc()

    status = "esuat" if fatal else run_status(stats)
    store.finish_run(run_id, status, {**stats, "eroare": fatal})
    if fatal:
        store.alert(run_id, "eroare", f"Superbet: citirea cotelor a eșuat ({fatal[:200]})")
    elif stats["fara_eveniment"]:
        store.alert(run_id, "avertisment",
                    f"Superbet: {len(stats['fara_eveniment'])} meciuri din program fără eveniment potrivit")
    log(json.dumps({"status": status, **stats}, ensure_ascii=False, indent=2, default=str))
    if args.iesire:
        with open(args.iesire, "w", encoding="utf-8") as f:
            json.dump({"status": status, "stats": stats, "meciuri": citit}, f, ensure_ascii=False, indent=2)
    return 1 if status == "esuat" else 0


def _best(cands, m):
    if not cands:
        return None
    from collectors.superbet import name_score
    return max(cands, key=lambda e: name_score(e.home, m["home"]) + name_score(e.away, m["away"]))


if __name__ == "__main__":
    sys.exit(main())
