"""Colector Unibet (unibet.ro): cote la cornere și cartonașe, ca reper de preț (nu se pariază acolo).

Deschide paginile publice cu Playwright și citește JSON-ul pe care pagina îl încarcă singură
(`sportsbff-ams.kindredext.net/sports-api/api/v2/views/...`); nu apelează API-ul direct.

Cum merge (verificat pe 6 dec 2026):
- pagina ligii `/betting/sports/filter/football/<țară>/<liga>` încarcă `views/lobby?...category=football:<țară>:<liga>`:
  lista meciurilor, fiecare cu `contestKey`, `name` („Gazde vs Oaspeți”) și `startDateTimeUtc.value` (UTC);
- pagina meciului `/betting/odds/football/<țară>/<liga>/<gazde>-vs-<oaspeți>/<contestKey>` are taburi (Cornere, Cartonașe);
  fiecare tab încarcă `views/contest-page?...contestKey=<id>&propositionGroupFilter=<cheia tabului>`;
- în răspuns, `contest.propositions[]` au `propositionKey`. `total_corners` (în `multi_total_corners`), `total_bookings`
  și `total_booking_points` au `variants[][]` cu opțiuni `optionType` TotalOver/TotalUnder, `total` (linia), `price`, `bettingOpen`.
Dacă formatul se schimbă, de obicei se repară KEYS.
"""
from __future__ import annotations

import random
import re
import time
import unicodedata
from datetime import datetime

from collectors.superbet import Event, OddRow

BASE = "https://www.unibet.ro/betting"
KEYS = {
    "lobby_part": "views/lobby",
    "contest_part": "views/contest-page",
    "filter_part": "propositionGroupFilter=",
    "name_sep": " vs ",
    "over": "TotalOver",
    "under": "TotalUnder",
    "cookie_btn": "#onetrust-accept-btn-handler",
    "tabs": ["Cornere", "Cartonașe"],
}
# Calea ligii pe unibet.ro (sub /betting/sports/filter/football/). Codurile sunt cele din collectors/flashscore.py.
# Superliga: Unibet nu are pagină separată pentru Liga 1; „romania” conține tot fotbalul românesc (potrivim după nume și oră).
UNIBET_LEAGUES = {
    "premier-league": ("england/premier_league", "england/premier-league"),
    "championship": ("england/championship", "england/championship"),
    "laliga": ("spain/la_liga", "spain/la-liga"),
    "serie-a": ("italy/serie_a", "italy/serie-a"),
    "bundesliga": ("germany/bundesliga", "germany/bundesliga"),
    "ligue-1": ("france/ligue_1", "france/ligue-1"),
    "superliga": ("romania", "romania"),
}
# propositionKey -> (piața noastră, regula de numărare). Cartonașele „puncte” și „număr” nu se amestecă cu Superbet
# până nu verificăm regulile (roșu, al doilea galben).
PROPOSITIONS = {
    "total_corners": ("cornere", None),
    "total_bookings": ("cartonase", "numar_unibet"),
    "total_booking_points": ("cartonase", "puncte_unibet"),
}


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def parse_lobby(payload: dict) -> list[Event]:
    """Meciurile din lista unei ligi (răspunsul `views/lobby`)."""
    found: dict[str, Event] = {}

    def walk(o):
        if isinstance(o, dict):
            key, name, start = o.get("contestKey"), o.get("name"), (o.get("startDateTimeUtc") or {}).get("value")
            if key and isinstance(name, str) and start and KEYS["name_sep"] in name and o.get("classification", "Fixture") == "Fixture":
                home, away = name.split(KEYS["name_sep"], 1)
                found[key] = Event(key, name, home.strip(), away.strip(),
                                   datetime.fromisoformat(start.replace("Z", "+00:00")))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(payload)
    return sorted(found.values(), key=lambda e: e.kickoff)


def parse_totals(payload: dict) -> list[OddRow]:
    """Totalurile pe tot meciul (peste/sub) dintr-un răspuns `views/contest-page`."""
    rows: dict[tuple, OddRow] = {}

    def add_options(prop, market, rule):
        opts = list(prop.get("options") or [])
        for group in prop.get("variants") or []:
            opts.extend(group if isinstance(group, list) else [group])
        for o in opts:
            side = {KEYS["over"]: "peste", KEYS["under"]: "sub"}.get(o.get("optionType"))
            line, price = o.get("total"), o.get("price")
            if line is None and o.get("variantKey"):
                try:
                    line = float(o["variantKey"])
                except ValueError:
                    pass
            if not side or line is None or not price or o.get("bettingOpen") is False:
                continue
            rows.setdefault((market, float(line), side, rule), OddRow(market, float(line), side, float(price), rule))

    def walk(o):
        if isinstance(o, dict):
            if o.get("propositionKey") in PROPOSITIONS:
                add_options(o, *PROPOSITIONS[o["propositionKey"]])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(payload)
    return sorted(rows.values(), key=lambda r: (r.market, r.counting_rule or "", r.line, r.side))


class UnibetBrowser:
    def __init__(self, log=print, headless: bool = True):
        self.log = log
        self.headless = headless
        self._lobbies: list[dict] = []
        self._contests: list[tuple[str, dict]] = []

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
        if "kindredext.net" not in url:
            return
        try:
            if KEYS["lobby_part"] in url:
                self._lobbies.append(resp.json())
            elif KEYS["contest_part"] in url:
                m = re.search(r"contestKey=([0-9a-f]+)", url)
                if m:
                    self._contests.append((m.group(1), resp.json()))
        except Exception:
            pass

    def _cookies(self):
        try:
            self.page.click(KEYS["cookie_btn"], timeout=3000)
        except Exception:
            pass

    def list_events(self, paths: tuple[str, ...]) -> list[Event]:
        """Meciurile unei ligi; încearcă pe rând variantele de adresă până vine o listă."""
        for path in paths:
            self._lobbies.clear()
            self.page.goto(f"{BASE}/sports/filter/football/{path}", wait_until="domcontentloaded", timeout=60000)
            self._cookies()
            for _ in range(12):
                if self._lobbies:
                    break
                self.page.wait_for_timeout(1000)
            self.page.wait_for_timeout(1500)
            events = {e.event_id: e for lob in self._lobbies for e in parse_lobby(lob)}
            time.sleep(random.uniform(1.0, 1.5))
            if events:
                return sorted(events.values(), key=lambda e: e.kickoff)
        return []

    def event_odds(self, ev: Event, league_path: str) -> list[OddRow]:
        """Deschide meciul și apasă taburile Cornere și Cartonașe; citește răspunsurile `contest-page`."""
        self._contests.clear()
        self.page.goto(f"{BASE}/odds/football/{league_path}/{slug(ev.home)}-vs-{slug(ev.away)}/{ev.event_id}",
                       wait_until="domcontentloaded", timeout=60000)
        self._cookies()
        self.page.wait_for_timeout(3000)
        for tab in KEYS["tabs"]:
            try:
                self.page.get_by_text(tab, exact=True).first.click(timeout=5000)
                self.page.wait_for_timeout(3500)
            except Exception:
                self.log(f"  tab „{tab}” negăsit la {ev.name}")
        time.sleep(random.uniform(1.0, 1.5))
        rows: dict[tuple, OddRow] = {}
        for key, payload in self._contests:
            if key == ev.event_id:
                for r in parse_totals(payload):
                    rows[(r.market, r.counting_rule, r.line, r.side)] = r
        return sorted(rows.values(), key=lambda r: (r.market, r.counting_rule or "", r.line, r.side))
