"""Probă: ce ligi noi au statistici de șuturi (Flashscore) și cote „Total șuturi” (Superbet).

Nu scrie nimic în baza de date și nu atinge biletele. Pentru fiecare ligă candidată:
- Flashscore: ultimele meciuri terminate din pagina „rezultate”; numără câte au șuturi totale și pe poartă;
- Superbet: potrivește meciurile din „program” cu lista Superbet (după nume) și citește piețele la 2 dintre ele.
Raport: tabel Markdown (în rezumatul rulării și în fișierul dat la --iesire).

  python -m jobs.proba_ligi --iesire proba_ligi.md
"""
from __future__ import annotations

import argparse
import traceback

from collectors.flashscore import FlashscoreBrowser
from collectors.superbet import SuperbetBrowser, name_score

# (nume, cale Flashscore). Căile sunt presupuse; dacă una nu există, raportul spune „fără meciuri”.
CANDIDATE = [
    ("Premier League (control)", "anglia/premier-league"),
    ("Eredivisie", "tarile-de-jos/eredivisie"),
    ("Primeira Liga", "portugalia/liga-portugal"),
    ("Pro League (Belgia)", "belgia/jupiler-pro-league"),
    ("Super Lig (Turcia)", "turcia/super-lig"),
    ("Premiership (Scoția)", "scotia/premiership"),
    ("Bundesliga (Austria)", "austria/bundesliga"),
    ("Super League (Elveția)", "elvetia/super-league"),
    ("Superliga (Danemarca)", "danemarca/superliga"),
    ("Super League (Grecia)", "grecia/super-league"),
    ("League One (Anglia)", "anglia/league-one"),
    ("Bundesliga 2", "germania/2-bundesliga"),
    ("Ligue 2", "franta/ligue-2"),
    ("LaLiga 2", "spania/laliga2"),
    ("Serie B", "italia/serie-b"),
    ("Ekstraklasa", "polonia/ekstraklasa"),
    ("Eliteserien", "norvegia/eliteserien"),
    ("Allsvenskan", "suedia/allsvenskan"),
]
N_STATS = 5
N_SUPERBET = 6   # vineri seara piețele de weekend sunt deschise; 6 meciuri pe ligă


def probe_flashscore(fs, path):
    done, _ = fs.list_matches(path, None, "rezultate", max_more_clicks=0)
    done = [m for m in done if m.finished][:N_STATS]
    ok = 0
    for m in done:
        try:
            st = fs.match_stats(m.url, m.flashscore_id)
        except Exception:
            st = None
        if st and all(s.columns.get(k) is not None for s in st for k in ("shots_total", "shots_on_target")):
            ok += 1
    upcoming, _ = fs.list_matches(path, None, "program", max_more_clicks=0)
    upcoming = [m for m in upcoming if not m.finished]
    return len(done), ok, upcoming


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--iesire", default="proba_ligi.md")
    args = p.parse_args(argv)

    rows = {}
    upcoming = {}
    with FlashscoreBrowser() as fs:
        for name, path in CANDIDATE:
            try:
                n, ok, up = probe_flashscore(fs, path)
                rows[name] = {"path": path, "n": n, "ok": ok, "up": len(up)}
                upcoming[name] = up
                print(f"[fs] {name}: {ok}/{n} cu șuturi, {len(up)} în program", flush=True)
            except Exception as e:  # noqa: BLE001
                rows[name] = {"path": path, "n": 0, "ok": 0, "up": 0, "err": str(e)[:80]}
                upcoming[name] = []
                traceback.print_exc()

    with SuperbetBrowser() as sb:
        events = sb.list_events()
        print(f"[superbet] {len(events)} evenimente în listă", flush=True)
        for name, _ in CANDIDATE:
            r = rows[name]
            matched = []
            for m in upcoming[name]:
                for ev in events:
                    if min(name_score(ev.home, m.home_name), name_score(ev.away, m.away_name)) >= 0.8:
                        matched.append(ev)
                        break
            r["sb_potrivite"] = len(matched)
            shots, lines = 0, set()
            for ev in matched[:N_SUPERBET]:
                try:
                    odds = sb.event_odds(ev.event_id)
                except Exception:
                    odds = []
                got = [o for o in odds if o.market == "suturi"]
                if got:
                    shots += 1
                    lines |= {o.line for o in got}
            r["sb_cu_suturi"] = f"{shots}/{min(len(matched), N_SUPERBET)}"
            r["linii"] = f"{min(lines)}–{max(lines)}" if lines else "-"
            print(f"[sb] {name}: potrivite {len(matched)}, cu șuturi {r['sb_cu_suturi']}", flush=True)

    out = ["| Ligă | Flashscore: meciuri cu șuturi | În program | Superbet: potrivite | Superbet cu „Total șuturi” | Linii |",
           "|---|---|---|---|---|---|"]
    for name, _ in CANDIDATE:
        r = rows[name]
        fs_txt = f"{r['ok']}/{r['n']}" + (f" ({r['err']})" if r.get("err") else "")
        out.append(f"| {name} | {fs_txt} | {r['up']} | {r['sb_potrivite']} | {r['sb_cu_suturi']} | {r['linii']} |")
    text = "\n".join(out)
    print(text)
    with open(args.iesire, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
