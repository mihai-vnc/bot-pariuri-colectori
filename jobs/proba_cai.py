"""Probă: găsește adresele Flashscore ale Eredivisie și Cupei României, citind paginile de țară. Doar citire."""
from __future__ import annotations

import sys

from collectors.flashscore import BASE, FlashscoreBrowser

JS = """() => [...document.querySelectorAll('a[href*="/fotbal/"]')].map(a => [a.innerText.trim().slice(0, 40), a.getAttribute('href')])"""


def main() -> int:
    with FlashscoreBrowser() as fs:
        fs._goto(f"{BASE}/fotbal/")
        fs.page.wait_for_timeout(3000)
        # încearcă să deschidă lista țărilor
        try:
            fs.page.get_by_text("Mai mult", exact=True).first.click(timeout=3000)
            fs.page.wait_for_timeout(1500)
        except Exception:
            pass
        links = fs.page.evaluate(JS)
        tari = [l for l in links if any(k in (l[0] + l[1]).lower() for k in ("olanda", "ţările", "țările", "tarile", "nether", "romania", "românia"))]
        print("țări găsite:", tari[:20], flush=True)
        for nume, href in tari[:6]:
            if href.count("/") < 3:
                continue
            fs._goto(BASE + href if href.startswith("/") else href)
            fs.page.wait_for_timeout(2500)
            ls = fs.page.evaluate(JS)
            print(f"\n== {nume} {href} ==", flush=True)
            for n, h in ls:
                if h.count("/") >= 3 and any(k in (n + h).lower() for k in ("eredivisie", "cupa", "cup", "beker", "knvb")):
                    print("  ", n, h, flush=True)
        for c in ("olanda", "tarile-de-jos", "romania"):
            fs._goto(f"{BASE}/fotbal/{c}/")
            fs.page.wait_for_timeout(2500)
            ls = fs.page.evaluate(JS)
            print(f"\n== /fotbal/{c}/ == titlu {fs.page.title()[:60]}", flush=True)
            for n, h in ls:
                if h.count("/") >= 3 and any(k in (n + h).lower() for k in ("eredivisie", "cupa", "cup", "beker", "knvb")):
                    print("  ", n, h, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
