"""Colector Superbet: cotele la totaluri (cornere, cartonașe, șuturi, șuturi pe poartă).

Deschide pagini publice superbet.ro cu Playwright și citește JSON-ul pe care pagina îl încarcă singură
(`page.on("response")`); nu apelează endpoint-uri cu antete făcute de noi.

Cum merge (verificat pe 6 dec 2026):
- pagina `/pariuri-sportive/fotbal` încarcă lista tuturor meciurilor de fotbal (`.../v3/ro-RO/events?...index=active-prematch&sports=5`),
  cu `fixture.event_name` de forma „Gazde·Oaspeți” și ora UTC; la listă vine doar piața principală;
- pagina unui meci `/cote/fotbal/<orice>-<eventId>` încarcă toate piețele (`.../events?events=<eventId>&...`); slug-ul din URL nu contează;
- fiecare piață are `odds[]`, iar fiecare cotă are `price`, `status` (1 = activă, 2 = suspendată) și `metadata.special_bet_value` (linia).

Dacă Superbet își schimbă formatul, de obicei se repară doar dicționarul KEYS.
"""
from __future__ import annotations

import re
import time
import random
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher

BASE = "https://superbet.ro"
LIST_URL = f"{BASE}/pariuri-sportive/fotbal"
MATCH_URL = f"{BASE}/cote/fotbal/meci-{{event_id}}"  # slug-ul nu contează

KEYS = {
    "sport_fotbal": 5,
    "separator": "·",
    "list_url_part": "index=active-prematch",
    "list_url_sport": "sports=5",
    "list_url_skip": "tournaments=",      # răspunsurile filtrate pe turneu sunt părți din lista mare
    "event_url_part": "events?events=",
    "active_status": 1,
    "cookie_btn": "#onetrust-accept-btn-handler",
}

# Numele pieței la Superbet (doar totalul pe meci, nu pe echipă) -> piața noastră.
MARKET_NAMES = {
    "Total cornere": "cornere",
    "Total cartonașe": "cartonase",
    "Total șuturi": "suturi",
    "Total șuturi pe poartă": "suturi_pe_poarta",
}

SIDES = {"peste": "peste", "sub": "sub"}


@dataclass
class Event:
    event_id: str
    name: str
    home: str
    away: str
    kickoff: datetime  # UTC


@dataclass
class OddRow:
    market: str
    line: float
    side: str
    price: float
    counting_rule: str | None = None


# ---------------------------------------------------------------------------
# Interpretare (funcții pure, cu teste)
# ---------------------------------------------------------------------------
def parse_event_list(payload: dict) -> list[Event]:
    """Meciurile de fotbal dintr-un răspuns `events?...index=active-prematch...`."""
    out = []
    for e in payload.get("events", []):
        f = e.get("fixture") or {}
        if f.get("sport_id") != KEYS["sport_fotbal"]:
            continue
        name = f.get("event_name") or ""
        if KEYS["separator"] not in name or not f.get("utc_date"):
            continue
        home, away = (s.strip() for s in name.split(KEYS["separator"], 1))
        kickoff = datetime.fromisoformat(f["utc_date"].replace("Z", "+00:00"))
        out.append(Event(str(e["event_id"]), name, home, away, kickoff))
    return out


def parse_markets(event: dict) -> list[OddRow]:
    """Cotele active la totalurile care ne interesează, dintr-un `events[0]` cu toate piețele."""
    rows, seen = [], set()
    for m in event.get("markets", []):
        market = MARKET_NAMES.get(m.get("name"))
        if not market:
            continue
        for o in m.get("odds", []):
            md = o.get("metadata") or {}
            side = SIDES.get(str(md.get("name", "")).split(" ")[0].lower())
            try:
                line = float(md.get("special_bet_value"))
                price = float(o.get("price"))
            except (TypeError, ValueError):
                continue
            if (not side or o.get("status") != KEYS["active_status"] or o.get("display") is False
                    or price <= 1):
                continue
            key = (market, line, side)
            if key in seen:
                continue
            seen.add(key)
            rows.append(OddRow(market, line, side, price))
    return rows


# ---------------------------------------------------------------------------
# Potrivirea cu meciurile din baza de date
# ---------------------------------------------------------------------------
def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(fc|cf|ac|as|sc|afc|us|ssc|fk|cs|acs|sk|1\.?)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def name_score(a: str, b: str) -> float:
    """1 = identice, 0.9 = unul conține toate cuvintele celuilalt (Nottingham / Nottingham Forest)."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    if ta <= tb or tb <= ta:
        return 0.9
    return SequenceMatcher(None, na, nb).ratio()


def match_event(event: Event, candidates: list[dict], max_minutes: int = 90,
                min_score: float = 0.8) -> dict | None:
    """Alege meciul nostru care corespunde evenimentului Superbet.

    `candidates`: [{id, kickoff (datetime cu fus), home, away, home_aliases, away_aliases}].
    Cere ora apropiată și ambele echipe potrivite; la egalitate câștigă scorul mai mare.
    """
    best, best_score = None, 0.0
    for c in candidates:
        if abs((c["kickoff"] - event.kickoff).total_seconds()) > max_minutes * 60:
            continue
        sh = max(name_score(event.home, n) for n in [c["home"], *c.get("home_aliases", [])])
        sa = max(name_score(event.away, n) for n in [c["away"], *c.get("away_aliases", [])])
        if min(sh, sa) < min_score:
            continue
        if sh + sa > best_score:
            best, best_score = c, sh + sa
    return best


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------
class SuperbetBrowser:
    def __init__(self, log=print, headless: bool = True):
        self.log = log
        self.headless = headless
        self._events: dict[str, dict] = {}   # eventId -> events[0] cu toate piețele
        self._list: dict[str, Event] = {}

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
        if "superbet-offer" not in url or "/events?" not in url:
            return
        try:
            payload = resp.json()
        except Exception:
            return
        if KEYS["event_url_part"] in url:
            m = re.search(r"events=(\d+)", url)
            evs = payload.get("events") or []
            if m and evs:
                self._events[m.group(1)] = evs[0]
        elif (KEYS["list_url_part"] in url and KEYS["list_url_sport"] in url
              and KEYS["list_url_skip"] not in url):
            for ev in parse_event_list(payload):
                self._list[ev.event_id] = ev

    def _cookies(self):
        try:
            self.page.click(KEYS["cookie_btn"], timeout=4000)
        except Exception:
            pass

    def list_events(self) -> list[Event]:
        self._list.clear()
        self.page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60000)
        self._cookies()
        for _ in range(12):  # lista mare vine singură; așteptăm cel mult ~12 s
            if self._list:
                break
            self.page.wait_for_timeout(1000)
        self.page.wait_for_timeout(2000)
        return sorted(self._list.values(), key=lambda e: e.kickoff)

    def event_odds(self, event_id: str) -> list[OddRow]:
        self._events.pop(event_id, None)
        self.page.goto(MATCH_URL.format(event_id=event_id), wait_until="domcontentloaded", timeout=60000)
        for _ in range(15):
            if event_id in self._events:
                break
            self.page.wait_for_timeout(1000)
        time.sleep(random.uniform(1.0, 1.5))
        ev = self._events.get(event_id)
        return parse_markets(ev) if ev else []


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
