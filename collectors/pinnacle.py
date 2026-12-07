"""Colector Pinnacle: prețuri de reper la cornere și cartonașe (nu se pariază acolo).

Deschide paginile publice ale ligilor pe pinnacle.com cu Playwright și citește JSON-ul pe care pagina îl încarcă
singură (`guest.api.arcadia.pinnacle.com/0.1/leagues/<id>/matchups` și `.../markets/straight`).
Nu apelează API-ul direct.

Cum e organizat (verificat pe date din 5 dec 2026):
- cornerele și cartonașele sunt „ligi speciale” („England - Premier League Corners” / „... Bookings”), dar meciurile lor
  vin în același răspuns `matchups` al ligii normale, cu `type: "matchup"`; `parent` arată meciul real (echipe, ora);
- cotele sunt în `markets/straight`, legate prin `matchupId`: `type: "total"`, `period: 0` = tot meciul,
  `prices[]` cu `designation` over/under, `points` = linia și `price` american.
Dacă formatul se schimbă, de obicei se repară KEYS.
"""
from __future__ import annotations

import re
import random
import time
import unicodedata
from datetime import datetime

from collectors.superbet import Event, OddRow

BASE = "https://www.pinnacle.com/en/soccer"
KEYS = {
    "api_host": "guest.api.arcadia.pinnacle.com",
    "special_suffix": {" Corners": "cornere", " Bookings": "cartonase"},
    "total_type": "total",
    "full_match_period": 0,
    "open_status": "open",
}
# Numele ligii la Pinnacle (pagina = slug-ul numelui). Codurile sunt cele din collectors/flashscore.py.
PINNACLE_LEAGUES = {
    "premier-league": "England - Premier League",
    "laliga": "Spain - La Liga",
    "serie-a": "Italy - Serie A",
    "bundesliga": "Germany - Bundesliga",
    "ligue-1": "France - Ligue 1",
    "championship": "England - Championship",
    "superliga": "Romania - Liga I",
}
# La cartonașe Pinnacle numără „puncte” (nu neapărat 1 per cartonaș): marcat ca să nu comparăm fără verificare.
COUNTING_RULES = {"cornere": None, "cartonase": "puncte_pinnacle"}


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def american_to_decimal(a: float) -> float:
    return round(1 + a / 100 if a > 0 else 1 + 100 / abs(a), 3)


def parse_special_events(matchups: list[dict]) -> list[dict]:
    """Meciurile speciale (cornere/cartonașe) cu echipele și ora meciului real."""
    out = []
    for m in matchups:
        if m.get("type") != "matchup":
            continue
        league_name = (m.get("league") or {}).get("name", "")
        kind = next((k for suf, k in KEYS["special_suffix"].items() if league_name.endswith(suf)), None)
        parent = m.get("parent") or {}
        parts = {p.get("alignment"): p.get("name") for p in parent.get("participants", [])}
        if not kind or not parts.get("home") or not parts.get("away") or not parent.get("startTime"):
            continue
        out.append({
            "matchup_id": m["id"], "market": kind, "league": league_name,
            "event": Event(str(m["id"]), f"{parts['home']}·{parts['away']} ({kind})", parts["home"],
                           parts["away"], datetime.fromisoformat(parent["startTime"].replace("Z", "+00:00")))})
    return out


def parse_totals(markets: list[dict], matchup_id: int, market: str) -> list[OddRow]:
    """Totalurile pe tot meciul (peste/sub) la linii multiple de 0,5; prețurile devin zecimale."""
    rows, seen = [], set()
    for mk in markets:
        if (mk.get("matchupId") != matchup_id or mk.get("type") != KEYS["total_type"]
                or mk.get("period") != KEYS["full_match_period"] or mk.get("status") != KEYS["open_status"]):
            continue
        for p in mk.get("prices", []):
            side = {"over": "peste", "under": "sub"}.get(p.get("designation"))
            pts, price = p.get("points"), p.get("price")
            if not side or pts is None or price is None or (pts * 2) % 1:
                continue
            key = (pts, side)
            if key in seen:
                continue
            seen.add(key)
            rows.append(OddRow(market, float(pts), side, american_to_decimal(price), COUNTING_RULES[market]))
    return sorted(rows, key=lambda r: (r.line, r.side))


class PinnacleBrowser:
    def __init__(self, log=print, headless: bool = True):
        self.log = log
        self.headless = headless
        self.matchups: dict[int, dict] = {}
        self.markets: list[dict] = []
        self.league_names: list[str] = []

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        self.page = self._browser.new_page(locale="en-GB")
        self.page.on("response", self._on_response)
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    def _on_response(self, resp):
        url = resp.url.split("?")[0]
        if KEYS["api_host"] not in url:
            return
        try:
            if url.endswith("/matchups"):
                for m in resp.json():
                    self.matchups[m["id"]] = m
            elif url.endswith("/markets/straight"):
                self.markets.extend(resp.json())
            elif url.endswith("/sports/29/leagues"):
                self.league_names = [lg["name"] for lg in resp.json()]
        except Exception:
            pass

    def load_league(self, league_name: str) -> bool:
        """Deschide pagina ligii; întoarce True dacă a venit lista de meciuri."""
        before = len(self.matchups)
        self.page.goto(f"{BASE}/{slug(league_name)}/matchups/", wait_until="domcontentloaded", timeout=60000)
        for _ in range(12):
            self.page.wait_for_timeout(1000)
            if len(self.matchups) > before:
                break
        self.page.wait_for_timeout(2000)
        time.sleep(random.uniform(1.0, 1.5))
        return len(self.matchups) > before
