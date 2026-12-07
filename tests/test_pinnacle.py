"""Teste pentru interpretarea JSON-ului Pinnacle (fără rețea). Formă verificată pe date din 5 dec 2026."""
from datetime import datetime, timezone

from collectors import pinnacle as pn


def special(mid, league, home="Newcastle United", away="Sunderland"):
    return {"id": mid, "type": "matchup", "league": {"name": league},
            "parent": {"startTime": "2026-12-06T14:00:00Z",
                       "participants": [{"alignment": "home", "name": home}, {"alignment": "away", "name": away}]}}


def total(mid, pts, over, under, period=0, status="open", typ="total"):
    return {"matchupId": mid, "type": typ, "period": period, "status": status,
            "prices": [{"designation": "over", "points": pts, "price": over},
                       {"designation": "under", "points": pts, "price": under}]}


def test_american_to_decimal():
    assert pn.american_to_decimal(150) == 2.5
    assert pn.american_to_decimal(-200) == 1.5
    assert pn.american_to_decimal(-111) == 1.901


def test_parse_special_events():
    ms = [special(1, "England - Premier League Corners"), special(2, "England - Premier League Bookings"),
          special(3, "England - Premier League"), {"id": 4, "type": "special", "league": {"name": "x Corners"}}]
    evs = pn.parse_special_events(ms)
    assert [(e["matchup_id"], e["market"]) for e in evs] == [(1, "cornere"), (2, "cartonase")]
    ev = evs[0]["event"]
    assert (ev.home, ev.away) == ("Newcastle United", "Sunderland")
    assert ev.kickoff == datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc)


def test_parse_totals_full_match_open_half_lines():
    mk = [total(1, 9.5, -111, -107), total(1, 8.5, -201, 152), total(1, 4.5, -108, -119, period=1),
          total(1, 9.0, -155, 123), total(1, 9.25, 100, 100), total(2, 7.5, 100, 100),
          total(1, 6.5, 100, 100, status="closed"), total(1, 5.5, 100, 100, typ="team_total")]
    rows = pn.parse_totals(mk, 1, "cornere")
    got = {(r.line, r.side): r.price for r in rows}
    assert got == {(8.5, "peste"): 1.498, (8.5, "sub"): 2.52, (9.0, "peste"): 1.645, (9.0, "sub"): 2.23,
                   (9.5, "peste"): 1.901, (9.5, "sub"): 1.935}
    assert all(r.counting_rule is None for r in rows)
    assert pn.parse_totals(mk, 1, "cartonase")[0].counting_rule == "puncte_pinnacle"


def test_slug():
    assert pn.slug("England - Premier League") == "england-premier-league"
