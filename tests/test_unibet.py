"""Teste pentru interpretarea JSON-ului Unibet (fără rețea). Formă verificată pe date din 6 dec 2026."""
from datetime import datetime, timezone

from collectors import unibet as ub


def opt(kind, line, price, open_=True):
    return {"optionType": kind, "total": line, "variantKey": str(line), "price": price, "bettingOpen": open_}


def over_under(key, lines):
    return {"propositionKey": key, "displayType": "OverUnder",
            "variants": [[opt("TotalOver", ln, o), opt("TotalUnder", ln, u)] for ln, o, u in lines]}


def contest_page(*props):
    return {"_typ": "GetContestPage", "contest": {"propositions": list(props)}}


def test_parse_lobby():
    lobby = {"view": {"groups": [{"matches": [
        {"classification": "Fixture", "contestKey": "abc", "name": "Newcastle United vs Sunderland",
         "startDateTimeUtc": {"value": "2026-12-06T14:00:00.000Z"}, "propositions": [{"contestKey": None}]},
        {"classification": "Fixture", "contestKey": "def", "name": "Tottenham vs Arsenal",
         "startDateTimeUtc": {"value": "2026-12-06T16:30:00.000Z"}},
        {"contestKey": "x", "name": "Fără separator", "startDateTimeUtc": {"value": "2026-12-06T16:30:00.000Z"}},
    ]}]}}
    evs = ub.parse_lobby(lobby)
    assert [e.event_id for e in evs] == ["abc", "def"]
    assert (evs[0].home, evs[0].away) == ("Newcastle United", "Sunderland")
    assert evs[0].kickoff == datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc)


def test_parse_totals_corners_nested_in_multi():
    page = contest_page({"propositionKey": "multi_total_corners", "multi": [
        over_under("total_corners", [(8.5, 1.6, 2.25), (9.5, 1.95, 1.8)]),
        over_under("total_corners_by_team", [(4.5, 1.5, 2.5)])]})
    rows = ub.parse_totals(page)
    got = {(r.market, r.line, r.side): (r.price, r.counting_rule) for r in rows}
    assert got == {("cornere", 8.5, "peste"): (1.6, None), ("cornere", 8.5, "sub"): (2.25, None),
                   ("cornere", 9.5, "peste"): (1.95, None), ("cornere", 9.5, "sub"): (1.8, None)}


def test_parse_totals_cards_rules_and_closed():
    closed = over_under("total_bookings", [(4.5, 1.7, 2.1)])
    closed["variants"][0][0]["bettingOpen"] = False
    page = contest_page(over_under("total_bookings", [(3.5, 1.4, 2.7)]),
                        over_under("total_booking_points", [(40.5, 1.8, 1.9)]),
                        over_under("1st_half_total_bookings", [(1.5, 1.5, 2.4)]), closed)
    got = {(r.market, r.counting_rule, r.line, r.side) for r in ub.parse_totals(page)}
    assert got == {("cartonase", "numar_unibet", 3.5, "peste"), ("cartonase", "numar_unibet", 3.5, "sub"),
                   ("cartonase", "numar_unibet", 4.5, "sub"),
                   ("cartonase", "puncte_unibet", 40.5, "peste"), ("cartonase", "puncte_unibet", 40.5, "sub")}


def test_slug():
    assert ub.slug("Atlético Madrid") == "atletico-madrid"
