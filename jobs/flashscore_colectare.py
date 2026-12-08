"""Colectare Flashscore -> Supabase.

Două moduri:
  rezultate  meciurile terminate (sezonul curent și/sau sezoane vechi): echipe, scor, arbitru,
             statistici. Reluabil: sare peste meciurile deja colectate.
  program    meciurile din următoarele N zile: ora, arbitrul (dacă e anunțat) și absențele.
  jucatori   statisticile pe jucător (șuturi, xG, poziție, notă) pentru meciurile deja în baza de date
  extins     trecerea unică din 7 dec 2026: pe lângă ce are `rezultate`, citește evenimentele, formațiile cu note
             și indisponibilii, cotele de referință, stadionul și statisticile din prima repriză. Reluabil
             (`matches.details_collected_at`). `cupe`: doar rezultatele cupelor (odihnă și rotație), fără statistici.

Exemple:
  python -m jobs.flashscore_colectare rezultate --ligi premier-league --sezoane curent,2025/2026
  python -m jobs.flashscore_colectare program --zile 3
  python -m jobs.flashscore_colectare rezultate --ligi superliga --limita 3 --proba --iesire proba.json

--proba nu scrie nimic în baza de date (nu are nevoie de chei); --iesire salvează ce s-a citit ca JSON.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
import time
from datetime import date, datetime, timedelta

from collectors.flashscore import LEAGUES, LEAGUES_BY_CODE, TZ, FlashscoreBrowser, stats_complete
from collectors.flashscore_extins import citeste_extins, citeste_jucatori


def current_season(today: date | None = None) -> str:
    t = today or date.today()
    return f"{t.year}/{t.year + 1}" if t.month >= 7 else f"{t.year - 1}/{t.year}"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Colectare Flashscore")
    p.add_argument("mod", choices=["rezultate", "program", "extins", "cupe", "jucatori"])
    p.add_argument("--ligi", default="toate", help="coduri separate prin virgulă (ex. premier-league,superliga)")
    p.add_argument("--sezoane", default="curent",
                   help="'curent' și/sau sezoane de forma 2025/2026, separate prin virgulă")
    p.add_argument("--zile", type=int, default=3, help="mod program: câte zile înainte")
    p.add_argument("--limita", type=int, default=0, help="maxim meciuri noi per ligă și sezon (0 = toate)")
    p.add_argument("--durata-max", type=int, default=0,
                   help="oprește frumos după atâtea minute (0 = fără limită); la următoarea rulare se continuă")
    p.add_argument("--reia", action="store_true", help="recitește și meciurile deja colectate")
    p.add_argument("--proba", action="store_true", help="nu scrie în baza de date")
    p.add_argument("--iesire", help="fișier JSON cu ce s-a citit (util cu --proba)")
    return p.parse_args(argv)


def pick_leagues(arg: str, mod: str = "rezultate") -> list[dict]:
    from collectors.flashscore import CUPE, CUPE_BY_CODE
    if mod == "cupe":
        if arg == "toate":
            return CUPE
        return [CUPE_BY_CODE[c.strip()] for c in arg.split(",") if c.strip() in CUPE_BY_CODE]
    if arg == "toate":
        from collectors.flashscore import LEAGUES_EXTRA
        return LEAGUES + LEAGUES_EXTRA if mod in ("extins", "jucatori") else LEAGUES
    out = []
    for code in arg.split(","):
        code = code.strip()
        if code not in LEAGUES_BY_CODE:
            raise SystemExit(f"Ligă necunoscută: {code}. Variante: {', '.join(LEAGUES_BY_CODE)}")
        out.append(LEAGUES_BY_CODE[code])
    return out


def needs_work(listed, known: dict | None, redo: bool, extins: bool = False) -> bool:
    """Decide dacă deschidem pagina meciului (colectarea e reluabilă)."""
    if known is None or redo:
        return True
    if extins:
        return listed.finished and not known.get("details_collected_at")
    return listed.finished and not known.get("stats_collected_at")


def collect_results(fs, store, league, league_id, season_arg, args, stats, log, extins: bool = False,
                    cupa: bool = False):
    season_url = None if season_arg == "curent" else season_arg
    listed, season = fs.list_matches(league["flashscore_path"], season_url, "rezultate")
    if season_arg != "curent":
        season = season_arg  # sezonul cerut e cel din URL
    else:
        season = season or current_season()
    key = f"{league['code']} {season}"
    stats[key] = {"in_lista": len(listed), "noi": 0, "cu_statistici": 0, "fara_statistici": 0, "erori": 0}
    if not listed:
        stats[key]["erori"] += 1
        return
    known = store.known_matches(league_id, season)
    if cupa:  # cupele: doar rezultatele, o singură dată
        todo = [m for m in listed if m.finished and (known.get(m.flashscore_id) is None or args.reia)]
    else:
        todo = [m for m in listed if needs_work(m, known.get(m.flashscore_id), args.reia, extins)]
    if args.limita:
        todo = todo[: args.limita]
    log(f"[{key}] {len(listed)} meciuri în listă, {len(todo)} de colectat")
    deadline = time.monotonic() + args.durata_max * 60 if args.durata_max else None
    for i, m in enumerate(todo, 1):
        if deadline and time.monotonic() > deadline:
            stats[key]["oprit_la_limita"] = len(todo) - i + 1
            log(f"[{key}] limita de timp atinsă; rămân {len(todo) - i + 1} meciuri pentru rularea următoare")
            break
        try:
            d = fs.match_details(m.url, m.flashscore_id)
            match_id = store.save_match(league, league_id, season, d)
            stats[key]["noi"] += 1
            ext = None
            if extins and d.status == "terminat":
                # înainte de orice altă pagină: evenimentele și cotele sunt pe sumarul deschis acum
                ext = citeste_extins(fs, m.url, m.flashscore_id, sumar_deja=True)
            if d.status == "terminat" and not cupa and (not extins or not known.get(m.flashscore_id, {}).get("stats_collected_at")):
                st = fs.match_stats(m.url, m.flashscore_id)
                home, away = st if st else (None, None)
                complete = bool(st) and stats_complete(home, away)
                store.save_stats(match_id, d, home, away, complete)
                stats[key]["cu_statistici" if complete else "fara_statistici"] += 1
            if ext is not None:
                store.save_extins(match_id, d, ext)
                stats[key]["cu_formatii"] = stats[key].get("cu_formatii", 0) + (1 if ext.get("formatii") else 0)
                stats[key]["cu_evenimente"] = stats[key].get("cu_evenimente", 0) + (1 if ext.get("evenimente") else 0)
                stats[key]["cu_repriza1"] = stats[key].get("cu_repriza1", 0) + (1 if ext.get("repriza1") else 0)
                stats[key]["cu_cote"] = stats[key].get("cu_cote", 0) + (1 if ext.get("cote") else 0)
            log(f"  {i}/{len(todo)} {d.home['name']} - {d.away['name']} {d.status}"
                f" {d.home_goals}-{d.away_goals} arbitru={d.referee and d.referee['name']}")
        except Exception as e:  # un meci stricat nu oprește restul
            stats[key]["erori"] += 1
            log(f"  {i}/{len(todo)} EROARE {m.flashscore_id} {m.home_name} - {m.away_name}: {e}")


def collect_players(fs, store, league, league_id, season_arg, args, stats, log):
    """Statisticile pe jucători pentru meciurile terminate deja în baza de date (o pagină pe meci). Reluabil."""
    season_url = None if season_arg == "curent" else season_arg
    listed, season = fs.list_matches(league["flashscore_path"], season_url, "rezultate")
    season = season_arg if season_arg != "curent" else (season or current_season())
    key = f"{league['code']} {season} jucători"
    stats[key] = {"in_lista": len(listed), "noi": 0, "cu_jucatori": 0, "fara_jucatori": 0, "erori": 0}
    known = store.known_matches(league_id, season)
    todo = [m for m in listed if m.finished and m.flashscore_id in known
            and (args.reia or not known[m.flashscore_id].get("players_collected_at"))]
    if args.limita:
        todo = todo[: args.limita]
    log(f"[{key}] {len(listed)} meciuri în listă, {len(todo)} de colectat")
    deadline = time.monotonic() + args.durata_max * 60 if args.durata_max else None
    for i, m in enumerate(todo, 1):
        if deadline and time.monotonic() > deadline:
            stats[key]["oprit_la_limita"] = len(todo) - i + 1
            break
        try:
            rows = citeste_jucatori(fs, m.url, m.flashscore_id)
            store.save_jucatori(known[m.flashscore_id]["id"], rows or [])
            stats[key]["noi"] += 1
            stats[key]["cu_jucatori" if rows else "fara_jucatori"] += 1
            if i % 25 == 0:
                log(f"  {i}/{len(todo)} {m.home_name} - {m.away_name}: {len(rows or [])} jucători")
        except Exception as e:
            stats[key]["erori"] += 1
            log(f"  {i}/{len(todo)} EROARE {m.flashscore_id}: {e}")


def collect_program(fs, store, league, league_id, args, stats, log):
    listed, season = fs.list_matches(league["flashscore_path"], None, "program")
    season = season or current_season()
    key = f"{league['code']} program"
    stats[key] = {"in_lista": len(listed), "in_fereastra": 0, "cu_absente": 0, "erori": 0}
    limit = datetime.now(TZ) + timedelta(days=args.zile)
    done = 0
    for m in listed:
        if args.limita and done >= args.limita:
            break
        try:
            d = fs.match_details(m.url, m.flashscore_id)
            if d.kickoff > limit:
                break  # lista e în ordine cronologică
            done += 1
            stats[key]["in_fereastra"] += 1
            match_id = store.save_match(league, league_id, season, d)
            absences = fs.match_absences(m.url, m.flashscore_id)
            if absences is not None:
                store.save_absences(match_id, d, absences)
                stats[key]["cu_absente"] += 1
            log(f"  {d.kickoff:%d.%m %H:%M} {d.home['name']} - {d.away['name']}"
                f" arbitru={d.referee and d.referee['name']} absente={'-' if absences is None else len(absences)}")
        except Exception as e:
            stats[key]["erori"] += 1
            log(f"  EROARE {m.flashscore_id} {m.home_name} - {m.away_name}: {e}")


def run_status(stats: dict) -> str:
    total = sum(v.get("noi", v.get("in_fereastra", 0)) for v in stats.values())
    errors = sum(v["erori"] for v in stats.values())
    if errors == 0:
        return "ok"
    if total == 0 or errors > total:
        return "esuat"
    return "partial"


def main(argv=None) -> int:
    args = parse_args(argv)
    log = lambda s: print(s, flush=True)  # noqa: E731
    if args.proba:
        from db.store import DryRunStore
        store = DryRunStore()
    else:
        from db.store import SupabaseStore
        store = SupabaseStore()

    leagues = pick_leagues(args.ligi, args.mod)
    seasons = [s.strip() for s in args.sezoane.split(",") if s.strip()]
    job = f"flashscore_{args.mod}"
    run_id = store.start_run(job, {"ligi": [lg["code"] for lg in leagues], "sezoane": seasons})
    stats: dict = {}
    fatal = None
    try:
        with FlashscoreBrowser(log=log) as fs:
            for league in leagues:
                league_id = store.ensure_league(league)
                try:
                    if args.mod == "jucatori":
                        for s in seasons:
                            collect_players(fs, store, league, league_id, s, args, stats, log)
                    elif args.mod in ("rezultate", "extins", "cupe"):
                        for s in seasons:
                            collect_results(fs, store, league, league_id, s, args, stats, log,
                                            extins=args.mod == "extins", cupa=args.mod == "cupe")
                    else:
                        collect_program(fs, store, league, league_id, args, stats, log)
                except Exception as e:
                    stats[f"{league['code']} lista"] = {"erori": 1, "noi": 0, "mesaj": str(e)[:300]}
                    log(f"[{league['code']}] EROARE la listă: {e}")
    except Exception as e:
        fatal = str(e)[:500]
        traceback.print_exc()

    status = "esuat" if fatal else run_status(stats)
    store.finish_run(run_id, status, {"pe_liga": stats, "eroare": fatal})
    for key, v in stats.items():
        if v.get("in_lista") == 0 or "mesaj" in v:
            store.alert(run_id, "eroare", f"Flashscore: nu am putut citi lista de meciuri pentru {key}")
    if status == "esuat":
        store.alert(run_id, "eroare", f"Colectarea Flashscore ({args.mod}) a eșuat")

    log(json.dumps({"status": status, "pe_liga": stats}, ensure_ascii=False, indent=2))
    if args.iesire:
        payload = getattr(store, "data", {"status": status, "pe_liga": stats})
        with open(args.iesire, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
    return 1 if status == "esuat" else 0


if __name__ == "__main__":
    sys.exit(main())
