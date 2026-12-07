"""Probă: care adrese Flashscore există (Eredivisie și cupele naționale). Doar citire."""
from __future__ import annotations

import sys

from collectors.flashscore import BASE, FlashscoreBrowser

CAI = """olanda/eredivisie tarile-de-jos/eredivisie olanda-tarile-de-jos/eredivisie
italia/coppa-italia italia/cupa-italiei-coppa-italia
portugalia/taca-de-portugal portugalia/cupa-portugaliei portugalia/taca-portugal
turcia/cupa-turciei turcia/turkish-cup turcia/ziraat-turkiye-kupasi turcia/cupa-turcia
romania/cupa-romaniei-betano romania/cupa-romaniei
scotia/scottish-cup scotia/cupa-scotiei scotia/fa-cup scotia/league-cup
grecia/cupa-greciei grecia/greek-cup grecia/cupa-grecia
polonia/cupa-poloniei polonia/polish-cup polonia/puchar-polski
belgia/cupa-belgiei belgia/belgian-cup belgia/croky-cup belgia/cupa-belgia
olanda/knvb-beker olanda/cupa-olandei tarile-de-jos/knvb-beker tarile-de-jos/cupa-olandei""".split()


def main() -> int:
    with FlashscoreBrowser() as fs:
        for c in CAI:
            url = f"{BASE}/fotbal/{c}/rezultate/"
            try:
                r = fs.page.goto(url, wait_until="domcontentloaded", timeout=30000)
                st = r.status if r else None
                n = 0
                if st and st < 400:
                    try:
                        fs.page.wait_for_selector("[id^='g_1_']", timeout=8000)
                        n = fs.page.locator("[id^='g_1_']").count()
                    except Exception:
                        n = 0
                print(f"{c}: HTTP {st}, {n} meciuri, titlu: {fs.page.title()[:70]}", flush=True)
            except Exception as e:
                print(f"{c}: EROARE {str(e)[:80]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
