"""Probă: verifică adresele găsite (Eredivisie, KNVB Beker, Cupa României). Doar citire."""
from __future__ import annotations

import sys

from collectors.flashscore import BASE, FlashscoreBrowser

CAI = ["t-rile-de-jos/eredivisie", "t-rile-de-jos/knvb-beker", "t-rile-de-jos/knvb-cup", "t-rile-de-jos/cupa-olandei",
       "romania/cupa-rom-niei-betano", "italia/coppa-italia", "turcia/turkish-cup", "polonia/polish-cup",
       "grecia/greek-cup", "belgia/belgian-cup", "scotia/scottish-cup", "scotia/league-cup", "portugalia/taca-de-portugal"]


def main() -> int:
    with FlashscoreBrowser() as fs:
        for c in CAI:
            for suf in ("", "-2025-2026"):
                url = f"{BASE}/fotbal/{c}{suf}/rezultate/"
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
                    print(f"{c}{suf}: HTTP {st}, {n} meciuri, titlu: {fs.page.title()[:60]}", flush=True)
                except Exception as e:
                    print(f"{c}{suf}: EROARE {str(e)[:80]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
