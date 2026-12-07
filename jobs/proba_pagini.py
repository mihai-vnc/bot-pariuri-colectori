"""Probă: ce pagini și ce date are Flashscore pentru un meci TERMINAT (formații, evenimente, cote 1X2, reprize).

Doar citire, câteva meciuri; scrie în jurnal textul paginilor și lista de linkuri/atribute, ca să scriem
parserele pe date reale. `python -m jobs.proba_pagini [liga] [sezon]`"""
from __future__ import annotations

import json
import sys

from collectors.flashscore import FlashscoreBrowser, SEL, page_url

INVENTAR = """() => {
  const ids = {};
  document.querySelectorAll('[data-testid]').forEach(e => { const k = e.getAttribute('data-testid'); ids[k] = (ids[k] || 0) + 1; });
  const links = [...new Set([...document.querySelectorAll('a[href*="/meci/"]')].map(a => a.getAttribute('href')))].slice(0, 60);
  const tabs = [...document.querySelectorAll('[role=tab], [class*=tab], [data-testid*=tab]')].map(e => (e.innerText || '').trim().slice(0, 40) + ' -> ' + (e.getAttribute('href') || e.querySelector('a')?.getAttribute('href') || '')).slice(0, 40);
  const inc = [...document.querySelectorAll('[class*=incident], [class*=smv__]')].slice(0, 6).map(e => e.outerHTML.slice(0, 700));
  return {ids, links, tabs, inc, text: document.body.innerText.slice(0, 4500)};
}"""


def arata(titlu: str, d: dict) -> None:
    print(f"\n===== {titlu} =====", flush=True)
    print("data-testid:", json.dumps(d["ids"], ensure_ascii=False), flush=True)
    print("linkuri:", *d["links"], sep="\n  ", flush=True)
    print("taburi:", *d["tabs"], sep="\n  ", flush=True)
    print("incidente (HTML):", *d["inc"], sep="\n  ", flush=True)
    print("--- text ---\n" + d["text"], flush=True)


def main(argv=None) -> int:
    liga = (argv or sys.argv[1:] or ["anglia/premier-league"])[0]
    sezon = (argv or sys.argv[1:] or [None, "2025/2026"])[1] if len(argv or sys.argv[1:]) > 1 else "2025/2026"
    with FlashscoreBrowser() as fs:
        listed, _ = fs.list_matches(liga, sezon, "rezultate", max_more_clicks=0)
        print(f"{len(listed)} meciuri în listă", flush=True)
        for m in [x for x in listed][:2]:
            print(f"\n######## {m.url} (mid {m.flashscore_id})", flush=True)
            for sub in ("", "echipele-de-start/", "statistici/total/"):
                url = page_url(m.url, m.flashscore_id, ("sumar/" + sub) if sub else "")
                try:
                    fs._goto(url)
                    fs.page.wait_for_timeout(2500)
                    arata(url, fs.page.evaluate(INVENTAR))
                except Exception as e:
                    print("EROARE", url, e, flush=True)
            # taburi de cote și de reprize: le căutăm după text în pagina meciului
            for text in ("Cote", "Cote 1X2"):
                pass
            sumar = page_url(m.url, m.flashscore_id, "")
            fs._goto(sumar)
            for eticheta in ("Cote", "Statistici", "Rezumat", "Sumar"):
                loc = fs.page.get_by_text(eticheta, exact=True)
                print(f"\n[buton '{eticheta}'] găsit: {loc.count()}", flush=True)
            # cotele: încercăm calea obișnuită Flashscore și o variantă
            for sub in ("cote/1x2/", "cote/cote-1x2/", "cote/", "sumar/statistici/repriza-1/", "sumar/statistici/1/"):
                url = page_url(m.url, m.flashscore_id, sub)
                try:
                    fs._goto(url)
                    fs.page.wait_for_timeout(2500)
                    d = fs.page.evaluate(INVENTAR)
                    d["links"] = [l for l in d["links"] if "cote" in l or "statistici" in l or "repriza" in l]
                    arata(url + f"  (titlu: {fs.page.title()})", d)
                except Exception as e:
                    print("EROARE", url, e, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
