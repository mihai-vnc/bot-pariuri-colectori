"""Probă 2: paginile de cote (peste/sub, ambele marchează) și listele cupelor europene/naționale.
Doar citire. `python -m jobs.proba_pagini`"""
from __future__ import annotations

import sys

from collectors.flashscore import FlashscoreBrowser, page_url

INVENTAR = """() => ({
  odds: [...document.querySelectorAll('[data-testid=wcl-oddsValue]')].slice(0, 12).map(e => e.innerText.trim()),
  rows: [...document.querySelectorAll('.ui-table__row, [class*=oddsRow], [data-testid*=odds]')].slice(0, 14).map(e => e.outerHTML.slice(0, 500)),
  text: document.body.innerText.split('Cotele afișate')[0].slice(-1800)})"""

CUPE = ["europa/liga-campionilor", "europa/europa-league", "europa/conference-league",
        "anglia/fa-cup", "anglia/efl-cup", "spania/copa-del-rey", "italia/cupa-italiei",
        "germania/dfb-pokal", "franta/cupa-frantei", "romania/cupa-romaniei"]


def main() -> int:
    with FlashscoreBrowser() as fs:
        listed, _ = fs.list_matches("anglia/premier-league", "2025/2026", "rezultate", max_more_clicks=0)
        m = listed[0]
        for sub in ("cote/peste-sub/", "cote/ambele-marcheaza/", "cote/handicap-asiatic/"):
            url = page_url(m.url, m.flashscore_id, sub)
            try:
                fs._goto(url)
                fs.page.wait_for_timeout(3000)
                d = fs.page.evaluate(INVENTAR)
                print(f"\n===== {url}\nvalori: {d['odds']}\nrânduri:", *d["rows"], sep="\n  ")
                print("--- text ---\n" + d["text"], flush=True)
            except Exception as e:
                print("EROARE", url, e, flush=True)
        for path in CUPE:
            for sezon in (None, "2025/2026"):
                try:
                    r, s = fs.list_matches(path, sezon, "rezultate", max_more_clicks=0)
                    print(f"\n[cupa] {path} sezon={sezon}: {len(r)} meciuri, sezon afișat {s}; primele: "
                          + "; ".join(f"{x.home_name}-{x.away_name} {x.home_goals}:{x.away_goals} [{x.round}]" for x in r[:3]), flush=True)
                except Exception as e:
                    print(f"\n[cupa] {path} sezon={sezon}: EROARE {str(e)[:100]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
