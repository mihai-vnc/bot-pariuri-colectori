"""Teste pentru interpretarea JSON-ului Superbet (fără rețea). Forma datelor: citită pe 6 dec 2026."""
from datetime import datetime, timedelta, timezone

from collectors import superbet as sb
from jobs.superbet_colectare import run_status, summarize


def odd(name, value, price, status=1, display=True):
    return {"price": price, "status": status, "display": display,
            "metadata": {"name": name, "special_bet_value": value}}


EVENT = {"markets": [
    {"name": "Total cornere", "odds": [
        odd("Sub 8.5", "8.5", 2.45), odd("Peste 8.5", "8.5", 1.5),
        odd("Sub 2.5", "2.5", 45), odd("Peste 2.5", "2.5", 1, status=2),   # suspendată
    ]},
    {"name": "Total cartonașe", "odds": [odd("Peste 4.5", "4.5", 1.76), odd("Sub 4.5", "4.5", 1.97)]},
    {"name": "Total șuturi pe poartă", "odds": [odd("Peste 6.5", "6.5", 1.02)]},
    {"name": "Total cornere Real Madrid", "odds": [odd("Peste 4.5", "4.5", 1.9)]},   # pe echipă: ignorat
    {"name": "Șuturi jucător", "odds": [odd("X - Peste 0.5", "sr:player:1-X-0.5", 1.2)]},
    {"name": "Total goluri", "odds": [odd("Peste 2.5", "2.5", 1.8)]},
]}


def test_parse_markets_keeps_only_active_match_totals():
    rows = sb.parse_markets(EVENT)
    got = {(r.market, r.line, r.side): r.price for r in rows}
    assert got == {("cornere", 8.5, "sub"): 2.45, ("cornere", 8.5, "peste"): 1.5,
                   ("cornere", 2.5, "sub"): 45.0, ("cartonase", 4.5, "peste"): 1.76,
                   ("cartonase", 4.5, "sub"): 1.97, ("suturi_pe_poarta", 6.5, "peste"): 1.02}
    assert summarize(rows)["cornere"] == [2.5, 8.5]


def test_parse_event_list():
    payload = {"events": [
        {"event_id": 1, "fixture": {"sport_id": 5, "event_name": "Brentford·Manchester City",
                                    "utc_date": "2026-12-06T15:15:00Z"}},
        {"event_id": 2, "fixture": {"sport_id": 2, "event_name": "A·B", "utc_date": "2026-12-06T15:15:00Z"}},
        {"event_id": 3, "fixture": {"sport_id": 5, "event_name": "Fără separator", "utc_date": "2026-12-06T15:15:00Z"}},
    ]}
    evs = sb.parse_event_list(payload)
    assert [(e.event_id, e.home, e.away) for e in evs] == [("1", "Brentford", "Manchester City")]
    assert evs[0].kickoff == datetime(2026, 12, 6, 15, 15, tzinfo=timezone.utc)


def cand(i, home, away, minutes=0, **kw):
    t = datetime(2026, 12, 6, 15, 15, tzinfo=timezone.utc) + timedelta(minutes=minutes)
    return {"id": i, "kickoff": t, "home": home, "away": away, **kw}


def event(home, away):
    return sb.Event("1", f"{home}·{away}", home, away, datetime(2026, 12, 6, 15, 15, tzinfo=timezone.utc))


def test_match_by_names_and_time():
    cs = [cand(1, "Nottingham", "Brighton"), cand(2, "Everton", "Fulham")]
    assert sb.match_event(event("Nottingham Forest", "Brighton & Hove Albion"), cs)["id"] == 1
    assert sb.match_event(event("Everton", "Fulham"), cs)["id"] == 2


def test_no_match_when_time_or_teams_differ():
    assert sb.match_event(event("Everton", "Fulham"), [cand(2, "Everton", "Fulham", minutes=300)]) is None
    assert sb.match_event(event("Everton", "Arsenal"), [cand(2, "Everton", "Fulham")]) is None


def test_alias_wins_over_name():
    c = cand(5, "Man City", "Brentford", home_aliases=["Manchester City"])
    assert sb.match_event(event("Manchester City", "Brentford"), [c])["id"] == 5


def test_run_status():
    assert run_status({"cu_cote": 5, "fara_cote": 0, "erori": 0}) == "ok"
    assert run_status({"cu_cote": 4, "fara_cote": 1, "erori": 0, "potrivite": 5}) == "partial"
    assert run_status({"cu_cote": 0, "fara_cote": 5, "erori": 0, "potrivite": 5}) == "esuat"
