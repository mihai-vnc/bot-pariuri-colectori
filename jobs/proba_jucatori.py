"""Probă: pagina „Statistici jucători" a unui meci terminat. Doar citire, 2 meciuri."""
from __future__ import annotations

import sys

from collectors.flashscore import FlashscoreBrowser, page_url

JS = """() => ({
  ids: Object.entries([...document.querySelectorAll('[data-testid]')].reduce((a, e) => { const k = e.getAttribute('data-testid'); a[k] = (a[k] || 0) + 1; return a; }, {})),
  links: [...new Set([...document.querySelectorAll('a[href*="statistici-jucator"]')].map(a => a.getAttribute('href')))].slice(0, 12),
  tables: [...document.querySelectorAll('.ui-table__row, [class*=playerStats], [class*=table]')].slice(0, 4).map(e => e.outerHTML.slice(0, 600)),
  text: document.body.innerText.slice(0, 5000)})"""


def main() -> int:
    with FlashscoreBrowser() as fs:
        listed, _ = fs.list_matches("anglia/premier-league", "2025/2026", "rezultate", max_more_clicks=0)
        for m in listed[:2]:
            for sub in ("sumar/statistici-jucator/",):
                url = page_url(m.url, m.flashscore_id, sub)
                fs._goto(url)
                fs.page.wait_for_timeout(4000)
                d = fs.page.evaluate(JS)
                print(f"\n===== {url}\nids: {d['ids']}\nlinks: {d['links']}\ntabele:", *d["tables"], sep="\n  ")
                print("--- text ---\n" + d["text"], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
