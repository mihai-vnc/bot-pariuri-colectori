"""Colector Flashscore: meciurile unei ligi, statisticile fiecărui meci, arbitrul și absențele.

Citește doar paginile publice flashscore.ro, ca un vizitator obișnuit (Playwright).
Nu apelează fluxul intern `*.flashscore.ninja` (vezi NOTES.md).

Împărțire:
- funcțiile `parse_*` sunt pure (primesc ce a extras pagina, întorc dict-uri) și au teste în tests/;
- `FlashscoreBrowser` deschide paginile și extrage datele brute cu un singur pas JavaScript per pagină.

Dacă Flashscore își schimbă pagina, de obicei se repară doar dicționarul SEL sau STAT_FIELDS.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

BASE = "https://www.flashscore.ro"
TZ = ZoneInfo("Europe/Bucharest")  # browserul rulează cu acest fus, deci orele din pagină sunt în ora României

# ---------------------------------------------------------------------------
# Selectori (verificați pe 5 dec 2026)
# ---------------------------------------------------------------------------
SEL = {
    "cookie_btn": "#onetrust-accept-btn-handler",
    # lista de meciuri a ligii (rezultate/ și program/)
    "match_row": "[id^='g_1_']",
    "row_link": "a.eventRowLink",
    "row_home": ".event__homeParticipant",
    "row_away": ".event__awayParticipant",
    "row_time": "[data-testid='wcl-stageTime']",
    "row_score_home": ".event__score--home",
    "row_score_away": ".event__score--away",
    "round_header": ".event__round",
    "show_more": "[data-testid='wcl-buttonLink'], .event__more",
    "show_more_text": "Arată mai multe meciuri",
    "season": ".heading__info",
    # pagina meciului (sumar)
    "home_link": ".duelParticipant__home a[href*='/echipa/']",
    "away_link": ".duelParticipant__away a[href*='/echipa/']",
    "home_name": ".duelParticipant__home .participant__participantName",
    "away_name": ".duelParticipant__away .participant__participantName",
    "start_time": ".duelParticipant__startTime",
    "status": ".fixedHeaderDuel__detailStatus",
    "score": ".detailScore__wrapper span",
    "breadcrumb": "[data-testid='wcl-breadcrumbs'] a, .tournamentHeader__country a",
    "match_info": "[data-testid='wcl-summaryMatchInformation']",
    # statistici
    "stat_row": "[data-testid='wcl-statistics']",
    "stat_label": "[data-testid='wcl-simple-text-01']",
    # formații / absențe
    "lineup_group": "[data-testid='wcl-lineupsGroup']",
    "lineup_group_title": "[data-testid='wcl-headerSection-text']",
    "player_left": "[data-testid='wcl-lineupsParticipantGeneral-left']",
    "player_right": "[data-testid='wcl-lineupsParticipantGeneral-right']",
    "player_name": "a[href*='/jucator/']",
    "player_reason": "[data-testid='wcl-caption-05']",
}

# Căi URL relative la pagina meciului (înainte de ?mid=...)
PATH_STATS = "sumar/statistici/total/"
PATH_LINEUPS = "sumar/echipele-de-start/"

# Grupurile din pagina de formații care înseamnă absență (titlul grupului, litere mici)
ABSENCE_GROUPS = {"nu joacă": "nu joacă", "improbabil": "improbabil", "incert": "incert"}

# Eticheta din pagina de statistici -> coloana din match_team_stats.
# Restul statisticilor merg în coloana `extra`, după numele lor.
STAT_FIELDS = {
    "Cornere": "corners",
    "Cartonașe galbene": "yellow_cards",
    "Cartonașe roșii": "red_cards",
    "Total șuturi": "shots_total",
    "Șuturi pe poartă": "shots_on_target",
    "Șuturi pe lângă poartă": "shots_off_target",
    "Șuturi blocate": "shots_blocked",
    "Faulturi": "fouls",
    "Centrări": "crosses",
    "Posesie minge": "possession",
    "Goluri așteptate (xG)": "xg",
    "xG pe poartă (xGOT)": "xgot",
}
INT_FIELDS = {"corners", "yellow_cards", "red_cards", "shots_total", "shots_on_target",
              "shots_off_target", "shots_blocked", "fouls", "crosses"}
# Fără acestea, statisticile meciului nu ajung pentru model.
REQUIRED_FIELDS = ("corners", "yellow_cards", "shots_total", "shots_on_target")

# Ligile urmărite (NOTES.md → Strategie). Codul e cheia stabilă din tabelul leagues.
LEAGUES = [
    {"code": "premier-league", "name": "Premier League", "country": "Anglia",
     "flashscore_path": "anglia/premier-league", "pinnacle_league_id": 1980,
     "pinnacle_corners_league_id": 5487},
    {"code": "laliga", "name": "LaLiga", "country": "Spania", "flashscore_path": "spania/laliga"},
    {"code": "serie-a", "name": "Serie A", "country": "Italia", "flashscore_path": "italia/serie-a"},
    {"code": "bundesliga", "name": "Bundesliga", "country": "Germania",
     "flashscore_path": "germania/bundesliga"},
    {"code": "ligue-1", "name": "Ligue 1", "country": "Franța", "flashscore_path": "franta/ligue-1"},
    {"code": "superliga", "name": "Superliga", "country": "România",
     "flashscore_path": "romania/superliga"},
    {"code": "championship", "name": "Championship", "country": "Anglia",
     "flashscore_path": "anglia/championship"},
    # Ligi adăugate pentru biletele C1/C2 (doar șuturi); căile verificate pe 7 dec 2026 (proba din Actions).
    {"code": "laliga-2", "name": "LaLiga 2", "country": "Spania", "flashscore_path": "spania/laliga2"},
    {"code": "serie-b", "name": "Serie B", "country": "Italia", "flashscore_path": "italia/serie-b"},
    {"code": "liga-portugal", "name": "Liga Portugal", "country": "Portugalia",
     "flashscore_path": "portugalia/liga-portugal"},
    {"code": "super-lig", "name": "Super Lig", "country": "Turcia", "flashscore_path": "turcia/super-lig"},
    {"code": "premiership", "name": "Premiership", "country": "Scoția", "flashscore_path": "scotia/premiership"},
    {"code": "super-league-grecia", "name": "Super League", "country": "Grecia",
     "flashscore_path": "grecia/super-league"},
    {"code": "ekstraklasa", "name": "Ekstraklasa", "country": "Polonia", "flashscore_path": "polonia/ekstraklasa"},
]
# Încă 4 ligi, doar pentru trecerea unică de colectare din 7 dec 2026 (modul `extins`): NU intră în joburile
# obișnuite (program, cote, bilete), ca să nu schimbe biletele și să nu consume minute în plus.
LEAGUES_EXTRA = [
    {"code": "pro-league-belgia", "name": "Pro League", "country": "Belgia", "flashscore_path": "belgia/jupiler-pro-league"},
    {"code": "bundesliga-2", "name": "Bundesliga 2", "country": "Germania", "flashscore_path": "germania/2-bundesliga"},
    {"code": "ligue-2", "name": "Ligue 2", "country": "Franța", "flashscore_path": "franta/ligue-2"},
    {"code": "league-one", "name": "League One", "country": "Anglia", "flashscore_path": "anglia/league-one"},
    {"code": "eredivisie", "name": "Eredivisie", "country": "Țările de Jos", "flashscore_path": "t-rile-de-jos/eredivisie"},
]
LEAGUES_BY_CODE = {lg["code"]: lg for lg in LEAGUES + LEAGUES_EXTRA}

# Cupe (doar rezultate, fără statistici): pentru odihnă și rotație. Căile verificate în Actions pe 7 dec 2026.
CUPE = [
    {"code": "liga-campionilor", "name": "Liga Campionilor", "country": "Europa", "flashscore_path": "europa/liga-campionilor", "kind": "cupa"},
    {"code": "europa-league", "name": "Europa League", "country": "Europa", "flashscore_path": "europa/europa-league", "kind": "cupa"},
    {"code": "conference-league", "name": "Conference League", "country": "Europa", "flashscore_path": "europa/conference-league", "kind": "cupa"},
    {"code": "fa-cup", "name": "FA Cup", "country": "Anglia", "flashscore_path": "anglia/fa-cup", "kind": "cupa"},
    {"code": "efl-cup", "name": "EFL Cup", "country": "Anglia", "flashscore_path": "anglia/efl-cup", "kind": "cupa"},
    {"code": "copa-del-rey", "name": "Copa del Rey", "country": "Spania", "flashscore_path": "spania/copa-del-rey", "kind": "cupa"},
    {"code": "dfb-pokal", "name": "DFB-Pokal", "country": "Germania", "flashscore_path": "germania/dfb-pokal", "kind": "cupa"},
    {"code": "cupa-frantei", "name": "Cupa Franței", "country": "Franța", "flashscore_path": "franta/cupa-frantei", "kind": "cupa"},
    {"code": "coppa-italia", "name": "Coppa Italia", "country": "Italia", "flashscore_path": "italia/coppa-italia", "kind": "cupa"},
    {"code": "taca-de-portugal", "name": "Taça de Portugal", "country": "Portugalia", "flashscore_path": "portugalia/taca-de-portugal", "kind": "cupa"},
    {"code": "cupa-turciei", "name": "Cupa Turciei", "country": "Turcia", "flashscore_path": "turcia/turkish-cup", "kind": "cupa"},
    {"code": "cupa-romaniei", "name": "Cupa României", "country": "România", "flashscore_path": "romania/cupa-rom-niei-betano", "kind": "cupa"},
    {"code": "scottish-cup", "name": "Scottish Cup", "country": "Scoția", "flashscore_path": "scotia/scottish-cup", "kind": "cupa"},
    {"code": "scottish-league-cup", "name": "Scottish League Cup", "country": "Scoția", "flashscore_path": "scotia/league-cup", "kind": "cupa"},
    {"code": "cupa-greciei", "name": "Cupa Greciei", "country": "Grecia", "flashscore_path": "grecia/greek-cup", "kind": "cupa"},
    {"code": "cupa-poloniei", "name": "Cupa Poloniei", "country": "Polonia", "flashscore_path": "polonia/polish-cup", "kind": "cupa"},
    {"code": "cupa-belgiei", "name": "Cupa Belgiei", "country": "Belgia", "flashscore_path": "belgia/belgian-cup", "kind": "cupa"},
    {"code": "knvb-beker", "name": "KNVB Beker", "country": "Țările de Jos", "flashscore_path": "t-rile-de-jos/knvb-beker", "kind": "cupa"},
]
CUPE_BY_CODE = {c["code"]: c for c in CUPE}


# ---------------------------------------------------------------------------
# Structuri de date
# ---------------------------------------------------------------------------
@dataclass
class ListedMatch:
    """Un rând din lista ligii (rezultate/ sau program/)."""
    flashscore_id: str
    url: str                 # pagina meciului, fără ?mid
    home_name: str
    away_name: str
    round: str | None
    finished: bool
    home_goals: int | None = None
    away_goals: int | None = None


@dataclass
class MatchDetails:
    """Ce citim din pagina de sumar a meciului."""
    flashscore_id: str
    home: dict               # {"flashscore_id", "slug", "name"}
    away: dict
    kickoff: datetime
    status: str              # programat / terminat / amanat / anulat / abandonat
    home_goals: int | None
    away_goals: int | None
    round: str | None
    referee: dict | None     # {"name", "country"}


@dataclass
class TeamStats:
    columns: dict = field(default_factory=dict)  # coloanele din match_team_stats
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Funcții pure de interpretare
# ---------------------------------------------------------------------------
def league_url(path: str, season: str | None, page: str) -> str:
    """page = 'rezultate' sau 'program'. season = '2025/2026' pentru arhivă, None pentru sezonul curent."""
    if season:
        a, b = season.split("/")
        path = f"{path}-{a}-{b}"
    return f"{BASE}/fotbal/{path}/{page}/"


def split_match_href(href: str) -> tuple[str, str] | None:
    """'https://…/meci/fotbal/a-ID1/b-ID2/?mid=XYZ' -> ('https://…/meci/fotbal/a-ID1/b-ID2/', 'XYZ')."""
    m = re.search(r"^(.*?/meci/fotbal/[^?#]+/)[^?#]*\?(?:.*&)?mid=([A-Za-z0-9]+)", href)
    if not m:
        return None
    base = m.group(1)
    if not base.startswith("http"):
        base = BASE + base
    return base, m.group(2)


def page_url(match_url: str, mid: str, sub: str = "") -> str:
    return f"{match_url}{sub}?mid={mid}"


def _to_int(txt: str | None) -> int | None:
    if txt is None:
        return None
    txt = txt.strip()
    return int(txt) if re.fullmatch(r"\d+", txt) else None


def parse_list_rows(rows: list[dict]) -> list[ListedMatch]:
    """rows vin din JS: {id, href, home, away, time, sh, sa, round, cls}."""
    out = []
    seen = set()
    for r in rows:
        split = split_match_href(r.get("href") or "")
        if not split:
            continue
        url, mid = split
        if mid in seen:
            continue
        seen.add(mid)
        sh, sa = _to_int(r.get("sh")), _to_int(r.get("sa"))
        scheduled = "scheduled" in (r.get("cls") or "")
        out.append(ListedMatch(
            flashscore_id=mid, url=url,
            home_name=(r.get("home") or "").strip(), away_name=(r.get("away") or "").strip(),
            round=clean_round(r.get("round")),
            finished=not scheduled and sh is not None and sa is not None,
            home_goals=sh, away_goals=sa,
        ))
    return out


def clean_round(txt: str | None) -> str | None:
    """'RUNDA 14' -> 'Runda 14'; 'PREMIER LEAGUE - RUNDA 14' -> 'Runda 14'."""
    if not txt:
        return None
    txt = txt.strip().split("\n")[0]
    if " - " in txt:
        txt = txt.split(" - ", 1)[1]
    return txt.strip().capitalize() or None


def parse_team_link(href: str | None, name: str | None) -> dict | None:
    """'/echipa/brentford/xYe7DwID/' -> {'flashscore_id': 'xYe7DwID', 'slug': 'brentford', 'name': ...}."""
    if not href:
        return None
    m = re.search(r"/echipa/([^/]+)/([A-Za-z0-9]+)/?", href)
    if not m:
        return None
    return {"slug": m.group(1), "flashscore_id": m.group(2), "name": (name or m.group(1)).strip()}


def parse_kickoff(txt: str) -> datetime:
    """'05.12.2026 22:00' (ora României) -> datetime cu fus orar."""
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})\s+(\d{1,2}):(\d{2})", txt or "")
    if not m:
        raise ValueError(f"oră de start necunoscută: {txt!r}")
    d, mo, y, h, mi = map(int, m.groups())
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


def parse_status(txt: str | None) -> str:
    t = (txt or "").strip().lower()
    if not t:
        return "programat"
    if "amânat" in t or "amanat" in t:
        return "amanat"
    if "anulat" in t:
        return "anulat"
    if "abandonat" in t or "întrerupt" in t or "intrerupt" in t:
        return "abandonat"
    if "final" in t or "după" in t or "dupa" in t:
        return "terminat"
    return "programat"  # în desfășurare etc.: îl tratăm ca neterminat


def parse_referee(info_text: str | None) -> dict | None:
    """Textul blocului „Informații meci”: 'ARBITRU:\\nGillett J.\\n (Aus)\\nSTADION: …'."""
    if not info_text:
        return None
    m = re.search(r"arbitru:\s*\n?\s*([^\n(]+?)\s*(?:\n?\s*\(([^)]+)\))?\s*(?:\n|$)", info_text, re.I)
    if not m:
        return None
    name = m.group(1).strip()
    if not name:
        return None
    country = m.group(2).strip() if m.group(2) else None
    return {"name": name, "country": country}


def referee_key(ref: dict) -> str:
    """Numele salvat în referees.name: include țara, ca să nu confundăm arbitri cu același nume scurt."""
    return f"{ref['name']} ({ref['country']})" if ref.get("country") else ref["name"]


def parse_details(mid: str, raw: dict) -> MatchDetails:
    """raw vine din JS pe pagina de sumar."""
    home = parse_team_link(raw.get("homeHref"), raw.get("homeName"))
    away = parse_team_link(raw.get("awayHref"), raw.get("awayName"))
    if not home or not away:
        raise ValueError("nu am găsit echipele în pagina meciului")
    status = parse_status(raw.get("status"))
    score = [s for s in (raw.get("score") or []) if re.fullmatch(r"\d+", (s or "").strip())]
    hg = ag = None
    if status == "terminat" and len(score) >= 2:
        hg, ag = int(score[0]), int(score[1])
    rnd = None
    for b in raw.get("breadcrumb") or []:
        if " - " in b:
            rnd = clean_round(b)
    return MatchDetails(
        flashscore_id=mid, home=home, away=away,
        kickoff=parse_kickoff(raw.get("start") or ""),
        status=status, home_goals=hg, away_goals=ag, round=rnd,
        referee=parse_referee(raw.get("info")),
    )


_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def _parse_stat_value(txt: str) -> dict | float | int | None:
    """'7' -> 7; '2.03' -> 2.03; '54%' -> 54.0; '86% (403/467)' -> {'procent': 86, 'reusite': 403, 'total': 467}."""
    txt = (txt or "").strip()
    frac = re.search(r"\((\d+)/(\d+)\)", txt)
    pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", txt)
    if frac:
        out = {"reusite": int(frac.group(1)), "total": int(frac.group(2))}
        if pct:
            out["procent"] = float(pct.group(1).replace(",", "."))
        return out
    if pct:
        return float(pct.group(1).replace(",", "."))
    m = _NUM.search(txt)
    if not m:
        return None
    v = m.group(0).replace(",", ".")
    return float(v) if "." in v else int(v)


def parse_stats(rows: list[dict]) -> tuple[TeamStats, TeamStats]:
    """rows vin din JS: {label, home, away} (home/away = textul complet al valorii, ex. '86% (403/467)').

    Pagina are o secțiune „Top statistici” care repetă unele rânduri: păstrăm prima apariție.
    """
    home, away = TeamStats(), TeamStats()
    seen = set()
    for r in rows:
        label = (r.get("label") or "").strip()
        if not label or label in seen:
            continue
        seen.add(label)
        hv, av = _parse_stat_value(r.get("home")), _parse_stat_value(r.get("away"))
        col = STAT_FIELDS.get(label)
        for team, v in ((home, hv), (away, av)):
            if col is None:
                if v is not None:
                    team.extra[label] = v
                continue
            if isinstance(v, dict):  # centrări: numărul încercat e „total”, reușitele merg în extra
                team.extra[label] = v
                v = v.get("total")
            if col in INT_FIELDS and v is not None:
                v = int(v)
            team.columns[col] = v
    # Flashscore nu afișează rândul de cartonașe roșii când nu a fost niciunul.
    # Dacă meciul are statistici, lipsa rândului înseamnă 0.
    if home.columns.get("corners") is not None:
        for team in (home, away):
            team.columns.setdefault("red_cards", 0)
            if "Cartonașe galbene" not in seen:
                team.columns.setdefault("yellow_cards", 0)
    return home, away


def stats_complete(home: TeamStats, away: TeamStats) -> bool:
    return all(t.columns.get(f) is not None for t in (home, away) for f in REQUIRED_FIELDS)


def parse_absences(groups: list[dict]) -> list[dict]:
    """groups vin din JS: {title, left: [{name, reason}], right: [...]}.

    Întoarce [{'side': 'home'|'away', 'player_name', 'reason'}]. Grupurile care nu sunt
    absențe (titulari, rezerve, antrenori) sunt ignorate.
    """
    out = []
    for g in groups:
        title = (g.get("title") or "").strip().lower()
        kind = ABSENCE_GROUPS.get(title)
        if not kind:
            continue
        for side, key in (("home", "left"), ("away", "right")):
            for p in g.get(key) or []:
                name = (p.get("name") or "").strip()
                if not name:
                    continue
                reason = (p.get("reason") or "").strip()
                out.append({"side": side, "player_name": name,
                            "reason": f"{kind}: {reason}" if reason else kind})
    return out


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------
JS_LIST = """(sel) => {
  const out = []; let round = null;
  const nodes = document.querySelectorAll(sel.round_header + ', ' + sel.match_row);
  for (const n of nodes) {
    if (n.matches(sel.round_header)) { round = n.innerText; continue; }
    const q = s => { const e = n.querySelector(s); return e ? e.innerText.trim() : null; };
    const a = n.querySelector(sel.row_link);
    out.push({id: n.id, href: a ? a.href : null, home: q(sel.row_home), away: q(sel.row_away),
              time: q(sel.row_time), sh: q(sel.row_score_home), sa: q(sel.row_score_away),
              round, cls: n.className});
  }
  return out;
}"""

JS_DETAILS = """(sel) => {
  const q = s => { const e = document.querySelector(s); return e ? e.innerText.trim() : null; };
  const h = s => { const e = document.querySelector(s); return e ? e.getAttribute('href') : null; };
  return {
    homeHref: h(sel.home_link), awayHref: h(sel.away_link),
    homeName: q(sel.home_name), awayName: q(sel.away_name),
    start: q(sel.start_time), status: q(sel.status),
    score: [...document.querySelectorAll(sel.score)].map(e => e.innerText.trim()),
    breadcrumb: [...document.querySelectorAll(sel.breadcrumb)].map(e => e.innerText.trim()),
    info: q(sel.match_info),
  };
}"""

JS_STATS = """(sel) => [...document.querySelectorAll(sel.stat_row)].map(r => {
  const row = r.firstElementChild;  // rândul: [valoare gazde, etichetă, valoare oaspeți]
  const parts = row ? [...row.children] : [];
  const lab = parts.length >= 3 ? parts[1] : null;
  return {
    label: lab ? (lab.querySelector(sel.stat_label) || lab).innerText.trim() : null,
    home: parts.length ? parts[0].innerText.replace(/\\s+/g, ' ').trim() : null,
    away: parts.length ? parts[parts.length - 1].innerText.replace(/\\s+/g, ' ').trim() : null,
  };
})"""

JS_LINEUPS = """(sel) => [...document.querySelectorAll(sel.lineup_group)].map(g => {
  const t = g.querySelector(sel.lineup_group_title);
  const players = s => [...g.querySelectorAll(s)].map(p => {
    const n = p.querySelector(sel.player_name); const r = p.querySelector(sel.player_reason);
    return {name: n ? n.innerText.trim() : null, reason: r ? r.innerText.trim() : null};
  });
  return {title: t ? t.innerText.trim() : null, left: players(sel.player_left), right: players(sel.player_right)};
})"""


def polite_pause() -> None:
    time.sleep(random.uniform(1.0, 1.5))


class FlashscoreBrowser:
    """Deschide paginile Flashscore cu Playwright. Folosește-l cu `with`."""

    def __init__(self, headless: bool = True, log=print):
        self.headless = headless
        self.log = log
        self._pw = self._browser = self.page = None
        self._cookies_done = False

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        ctx = self._browser.new_context(locale="ro-RO", timezone_id="Europe/Bucharest",
                                        viewport={"width": 1366, "height": 900})
        self.page = ctx.new_page()
        self.page.set_default_timeout(30000)
        return self

    def __exit__(self, *exc):
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def _goto(self, url: str) -> None:
        polite_pause()
        resp = self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if resp is not None and resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} la {url}")
        if not self._cookies_done:
            try:
                self.page.click(SEL["cookie_btn"], timeout=4000)
            except Exception:
                pass
            self._cookies_done = True

    # --- lista ligii ---------------------------------------------------------
    def list_matches(self, league_path: str, season: str | None, page: str = "rezultate",
                     max_more_clicks: int = 40) -> tuple[list[ListedMatch], str | None]:
        """Toate meciurile din pagina ligii; apasă „Arată mai multe meciuri” până nu mai apare.
        Întoarce și sezonul afișat (ex. '2026/2027')."""
        url = league_url(league_path, season, page)
        self._goto(url)
        try:
            self.page.wait_for_selector(SEL["match_row"], timeout=20000)
        except Exception:
            self.log(f"  [flashscore] niciun meci la {url}")
            return [], None
        for _ in range(max_more_clicks):
            before = self.page.locator(SEL["match_row"]).count()
            btn = self.page.get_by_text(SEL["show_more_text"], exact=True)
            if btn.count() == 0:
                break
            try:
                btn.first.scroll_into_view_if_needed(timeout=5000)
                btn.first.click(timeout=5000)
            except Exception:
                break
            try:
                self.page.wait_for_function(
                    "([s, n]) => document.querySelectorAll(s).length > n",
                    arg=[SEL["match_row"], before], timeout=15000)
            except Exception:
                break
            time.sleep(random.uniform(1.0, 1.5))
        rows = self.page.evaluate(JS_LIST, SEL)
        season_txt = None
        try:
            season_txt = self.page.locator(SEL["season"]).first.inner_text(timeout=3000).strip()
        except Exception:
            pass
        if not season_txt or not re.fullmatch(r"\d{4}/\d{4}", season_txt):
            season_txt = season
        return parse_list_rows(rows), season_txt

    # --- un meci -------------------------------------------------------------
    def match_details(self, match_url: str, mid: str) -> MatchDetails:
        self._goto(page_url(match_url, mid))
        self.page.wait_for_selector(SEL["start_time"], timeout=20000)
        try:  # blocul cu arbitrul se încarcă puțin după restul paginii
            self.page.wait_for_selector(SEL["match_info"], timeout=8000)
        except Exception:
            pass
        raw = self.page.evaluate(JS_DETAILS, SEL)
        return parse_details(mid, raw)

    def match_stats(self, match_url: str, mid: str) -> tuple[TeamStats, TeamStats] | None:
        self._goto(page_url(match_url, mid, PATH_STATS))
        try:
            self.page.wait_for_selector(SEL["stat_row"], timeout=15000)
        except Exception:
            return None  # meci fără statistici (ex. Superliga, sezoane vechi)
        self.page.wait_for_timeout(500)
        rows = self.page.evaluate(JS_STATS, SEL)
        if not rows:
            return None
        return parse_stats(rows)

    def match_absences(self, match_url: str, mid: str) -> list[dict] | None:
        """None = pagina de formații nu există încă; [] = nicio absență anunțată."""
        try:
            self._goto(page_url(match_url, mid, PATH_LINEUPS))
        except RuntimeError:
            return None
        try:
            self.page.wait_for_selector(SEL["lineup_group"], timeout=15000)
        except Exception:
            return None
        return parse_absences(self.page.evaluate(JS_LINEUPS, SEL))
