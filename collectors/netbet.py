"""Colector NetBet (sport.netbet.ro): cote la cornere, ca reper de preț (nu se pariază acolo).

Deschide paginile publice cu Playwright și citește JSON-ul pe care pagina îl încarcă singură
(`api.sportify.bet/...`); nu apelează API-ul direct.

Cum merge (verificat pe 6 dec 2026):
- pagina ligii `/fotbal/<liga>/` încarcă `api/content/inventory-events?...competition=<liga>`: `tree[].competitions[].events[]`
  cu `id` („1-31651197”), `home_team`, `away_team`, `starts_at` (UTC);
- pagina meciului `/fotbal/<liga>/<gazde>-vs-<oaspeți>-<număr din id>/` încarcă `v1/tips/fixtures?...event_id=<id>`, care are
  piețele populare cu cote: `…[].{id, name, bets[]:{name Over/Under, line, odds}}`. „Total Corners” (id 6507) are 20+ linii.
- Limite: cotele de cartonașe NU vin în această pagină în browserul simplu (tab-ul „Cartonașe” nu se afișează fără
  conectare/rețeaua pe care o folosește aplicația prin websocket); de aceea colectăm doar cornerele.
  Dacă „Total Cards” apare totuși în răspuns, îl salvăm (doar galbene la NetBet, vezi NOTES.md).
Dacă formatul se schimbă, de obicei se repară KEYS.
"""
from __future__ import annotations

import json
import random
import re
import time
import unicodedata
from datetime import datetime

from collectors.superbet import Event, OddRow

BASE = "https://sport.netbet.ro/fotbal"
KEYS = {
    "list_part": "inventory-events",
    "tips_part": "tips/fixtures",
    "event_param": "event_id=",
    "cookie_btn": "#onetrust-accept-btn-handler",
    "sides": {"Over": "peste", "Under": "sub"},
}
# Numele pieței în răspunsul NetBet -> (piața noastră, regula de numărare).
MARKET_NAMES = {
    "Total Corners": ("cornere", None),
    "Total Cards": ("cartonase", "galbene_netbet"),
    "Total Bookings": ("cartonase", "galbene_netbet"),
}
# Adresa ligii pe sport.netbet.ro (`/fotbal/<adresa>/`). Codurile sunt cele din collectors/flashscore.py.
NETBET_LEAGUES = {
    "premier-league": "anglia-premier-league",
    "championship": "anglia-championship",
    "laliga": "spania-la-liga",
    "serie-a": "italia-serie-a",
    "bundesliga": "germania-bundesliga",
    "ligue-1": "franta-ligue-1",
    "superliga": "romania-liga-1",
}


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def parse_event_list(payload: dict) -> list[Event]:
    """Meciurile dintr-un răspuns `inventory-events`."""
    out = []
    for tree in payload.get("tree", []):
        for comp in tree.get("competitions", []):
            for e in comp.get("events", []):
                home, away, start = e.get("home_team"), e.get("away_team"), e.get("starts_at")
                if not (e.get("id") and home and away and start) or e.get("is_live"):
                    continue
                out.append(Event(str(e["id"]), e.get("name") or f"{home} vs {away}", home, away,
                                 datetime.fromisoformat(start.replace("Z", "+00:00"))))
    return sorted(out, key=lambda e: e.kickoff)


def event_url(ev: Event, league_path: str) -> str:
    return f"{BASE}/{league_path}/{slug(ev.home)}-vs-{slug(ev.away)}-{ev.event_id.split('-')[-1]}/"


def parse_markets(payload) -> list[OddRow]:
    """Totalurile (peste/sub) la cornere/cartonașe dintr-un răspuns `tips/fixtures`."""
    rows: dict[tuple, OddRow] = {}

    def walk(o):
        if isinstance(o, dict):
            target = MARKET_NAMES.get(o.get("name")) if isinstance(o.get("bets"), list) else None
            if target:
                market, rule = target
                for b in o["bets"]:
                    side = KEYS["sides"].get(b.get("name"))
                    try:
                        line, price = float(b["line"]), float(b["odds"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if side and price > 1:
                        rows.setdefault((market, rule, line, side), OddRow(market, line, side, price, rule))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(payload)
    return sorted(rows.values(), key=lambda r: (r.market, r.line, r.side))


class NetbetBrowser:
    def __init__(self, log=print, headless: bool = True):
        self.log = log
        self.headless = headless
        self._lists: list[dict] = []
        self._tips: list[tuple[str, dict]] = []

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        ctx = self._browser.new_context(locale="ro-RO", timezone_id="Europe/Bucharest")
        self.page = ctx.new_page()
        self.page.on("response", self._on_response)
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    def _on_response(self, resp):
        url = resp.url
        if "sportify.bet" not in url:
            return
        try:
            if KEYS["list_part"] in url:
                self._lists.append(resp.json())
            elif KEYS["tips_part"] in url and KEYS["event_param"] in url:
                m = re.search(r"event_id=([0-9-]+)", url)
                if m:
                    self._tips.append((m.group(1), json.loads(resp.text())))
        except Exception:
            pass

    def _cookies(self):
        try:
            self.page.click(KEYS["cookie_btn"], timeout=3000)
        except Exception:
            pass

    def list_events(self, league_path: str) -> list[Event]:
        self._lists.clear()
        self.page.goto(f"{BASE}/{league_path}/", wait_until="domcontentloaded", timeout=60000)
        self._cookies()
        for _ in range(12):
            if self._lists:
                break
            self.page.wait_for_timeout(1000)
        self.page.wait_for_timeout(1500)
        time.sleep(random.uniform(1.0, 1.5))
        events = {e.event_id: e for lst in self._lists for e in parse_event_list(lst)}
        return sorted(events.values(), key=lambda e: e.kickoff)

    def event_odds(self, ev: Event, league_path: str) -> list[OddRow]:
        self._tips.clear()
        self.page.goto(event_url(ev, league_path), wait_until="domcontentloaded", timeout=60000)
        for _ in range(12):
            if any(k == ev.event_id for k, _ in self._tips):
                break
            self.page.wait_for_timeout(1000)
        self.page.wait_for_timeout(1500)
        time.sleep(random.uniform(1.0, 1.5))
        rows: dict[tuple, OddRow] = {}
        for key, payload in self._tips:
            if key == ev.event_id:
                for r in parse_markets(payload):
                    rows[(r.market, r.counting_rule, r.line, r.side)] = r
        return sorted(rows.values(), key=lambda r: (r.market, r.line, r.side))
