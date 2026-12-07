"""Teste pentru interpretarea JSON-ului NetBet (fără rețea). Formă verificată pe date din 6 dec 2026."""
from datetime import datetime, timezone

from collectors import netbet as nb


def test_parse_event_list_and_url():
    payload = {"tree": [{"competitions": [{"events": [
        {"id": "1-31651197", "home_team": "Newcastle", "away_team": "Sunderland", "name": "Newcastle vs Sunderland",
         "starts_at": "2026-12-06T14:00:00.000000Z", "is_live": False},
        {"id": "1-2", "home_team": "A", "away_team": "B", "starts_at": "2026-12-06T15:00:00.000000Z", "is_live": True},
        {"id": "1-3", "home_team": None, "away_team": "B", "starts_at": "2026-12-06T15:00:00.000000Z"}]}]}]}
    evs = nb.parse_event_list(payload)
    assert [e.event_id for e in evs] == ["1-31651197"]
    assert evs[0].kickoff == datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc)
    assert nb.event_url(evs[0], "anglia-premier-league") == \
        "https://sport.netbet.ro/fotbal/anglia-premier-league/newcastle-vs-sunderland-31651197/"


def test_parse_markets_corners_only_totals():
    payload = {"params": {"markets": [
        {"id": "6507", "name": "Total Corners", "bets": [
            {"name": "Under", "line": "9.5", "id": "1", "odds": 1.82}, {"name": "Over", "line": "9.5", "id": "2", "odds": 1.88},
            {"name": "Over", "line": "9", "id": "3", "odds": 1.65}, {"name": "Under", "line": "9", "id": "4", "odds": 2.1}]},
        {"id": "5500", "name": "Total Goals", "bets": [{"name": "Over", "line": "2.5", "id": "5", "odds": 1.9}]},
        {"id": "5498", "name": "1X2", "bets": [{"name": "1", "id": "6", "odds": 1.77}]}]}}
    got = {(r.market, r.line, r.side): r.price for r in nb.parse_markets(payload)}
    assert got == {("cornere", 9.5, "sub"): 1.82, ("cornere", 9.5, "peste"): 1.88,
                   ("cornere", 9.0, "peste"): 1.65, ("cornere", 9.0, "sub"): 2.1}


def test_parse_markets_cards_use_yellow_rule():
    payload = [{"name": "Total Cards", "bets": [{"name": "Over", "line": "3.5", "odds": 1.5},
                                                {"name": "Under", "line": "3.5", "odds": 2.4}]}]
    rows = nb.parse_markets(payload)
    assert {(r.market, r.counting_rule) for r in rows} == {("cartonase", "galbene_netbet")}
