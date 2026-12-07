"""Teste pentru interpretarea paginilor Flashscore (fără rețea).

Datele de intrare imită ce extrage JavaScript-ul din pagini reale (5 dec 2026).
"""
from datetime import date

from collectors import flashscore as fs
from jobs.flashscore_colectare import current_season, needs_work, run_status

STATS_ROWS = [  # Brentford - Manchester City 1-1, 5 dec 2026 (secțiunea „Top” repetă rânduri)
    {"label": "Goluri așteptate (xG)", "home": "2.03", "away": "2.28"},
    {"label": "Posesie minge", "home": "54%", "away": "46%"},
    {"label": "Total șuturi", "home": "14", "away": "17"},
    {"label": "Cornere", "home": "7", "away": "4"},
    {"label": "Cartonașe galbene", "home": "1", "away": "1"},
    {"label": "Goluri așteptate (xG)", "home": "2.03", "away": "2.28"},
    {"label": "xG pe poartă (xGOT)", "home": "1.84", "away": "1.50"},
    {"label": "Total șuturi", "home": "14", "away": "17"},
    {"label": "Șuturi pe poartă", "home": "4", "away": "7"},
    {"label": "Șuturi pe lângă poartă", "home": "8", "away": "2"},
    {"label": "Șuturi blocate", "home": "2", "away": "8"},
    {"label": "Pase", "home": "86% (403/467)", "away": "(341/406) 84%"},
    {"label": "Centrări", "home": "15% (4/26)", "away": "7% (1/15)"},
    {"label": "Faulturi", "home": "19", "away": "15"},
    {"label": "Ofsaiduri", "home": "3", "away": "1"},
]


def test_parse_stats_columns_and_extra():
    home, away = fs.parse_stats(STATS_ROWS)
    assert home.columns["corners"] == 7 and away.columns["corners"] == 4
    assert home.columns["shots_total"] == 14 and away.columns["shots_on_target"] == 7
    assert home.columns["yellow_cards"] == 1
    assert home.columns["red_cards"] == 0  # rândul lipsește = niciun roșu
    assert home.columns["fouls"] == 19
    assert home.columns["possession"] == 54.0
    assert home.columns["xg"] == 2.03 and away.columns["xgot"] == 1.50
    assert home.columns["crosses"] == 26 and home.extra["Centrări"]["reusite"] == 4
    assert home.extra["Pase"] == {"reusite": 403, "total": 467, "procent": 86.0}
    assert away.extra["Pase"]["procent"] == 84.0
    assert home.extra["Ofsaiduri"] == 3
    assert fs.stats_complete(home, away)


def test_stats_incomplete_without_corners():
    home, away = fs.parse_stats([{"label": "Total șuturi", "home": "10", "away": "5"}])
    assert not fs.stats_complete(home, away)
    assert "red_cards" not in home.columns  # fără statistici nu presupunem 0


def test_parse_list_rows():
    rows = [
        {"href": "https://www.flashscore.ro/meci/fotbal/brighton-2XrRecc3/nottingham-UsushcZr/?mid=r73NIOYg",
         "home": "Nottingham", "away": "Brighton", "time": "05.12. 19:30", "sh": "0", "sa": "2",
         "round": "RUNDA 14", "cls": "event__match event__match--twoLine"},
        {"href": "https://www.flashscore.ro/meci/fotbal/everton-KluSTr9s/fulham-69ZiU2Om/?mid=4MXlHBck",
         "home": "Everton", "away": "Fulham", "time": "16:00", "sh": None, "sa": None,
         "round": "RUNDA 15", "cls": "event__match event__match--scheduled"},
        {"href": None, "home": "x", "away": "y"},
    ]
    out = fs.parse_list_rows(rows)
    assert len(out) == 2
    assert out[0].flashscore_id == "r73NIOYg"
    assert out[0].url == "https://www.flashscore.ro/meci/fotbal/brighton-2XrRecc3/nottingham-UsushcZr/"
    assert out[0].finished and out[0].home_goals == 0 and out[0].round == "Runda 14"
    assert not out[1].finished


def test_parse_details_and_referee():
    raw = {
        "homeHref": "/echipa/brentford/xYe7DwID/", "awayHref": "/echipa/manchester-city/Wtn9Stg0/",
        "homeName": "Brentford", "awayName": "Manchester City",
        "start": "05.12.2026 22:00", "status": "Final", "score": ["1", "-", "1"],
        "breadcrumb": ["FOTBAL", "ANGLIA", "PREMIER LEAGUE - RUNDA 14"],
        "info": "ARBITRU:\nGillett J.\n (Aus)\nSTADION:\nGtech Community Stadium\n (London)",
    }
    d = fs.parse_details("0QrBOg5F", raw)
    assert d.home == {"slug": "brentford", "flashscore_id": "xYe7DwID", "name": "Brentford"}
    assert d.away["flashscore_id"] == "Wtn9Stg0"
    assert d.status == "terminat" and (d.home_goals, d.away_goals) == (1, 1)
    assert d.kickoff.isoformat() == "2026-12-05T22:00:00+02:00"
    assert d.round == "Runda 14"
    assert d.referee == {"name": "Gillett J.", "country": "Aus"}
    assert fs.referee_key(d.referee) == "Gillett J. (Aus)"


def test_scheduled_match_has_no_score():
    raw = {"homeHref": "/echipa/everton/KluSTr9s/", "awayHref": "/echipa/fulham/69ZiU2Om/",
           "start": "06.12.2026 16:00", "status": "", "score": [], "info": None}
    d = fs.parse_details("4MXlHBck", raw)
    assert d.status == "programat" and d.home_goals is None and d.referee is None


def test_parse_status():
    assert fs.parse_status("Amânat") == "amanat"
    assert fs.parse_status("Abandonat") == "abandonat"
    assert fs.parse_status("Anulat") == "anulat"
    assert fs.parse_status("FINAL") == "terminat"
    assert fs.parse_status("După prelungiri") == "terminat"


def test_parse_absences():
    groups = [
        {"title": "Titulari", "left": [{"name": "Pickford J.", "reason": None}], "right": []},
        {"title": "Nu joacă",
         "left": [{"name": "Norgaard C.", "reason": "Accidentare tendonul lui Ahile"}],
         "right": [{"name": "Bobb O.", "reason": "Accidentare vintre"}]},
        {"title": "Improbabil", "left": [], "right": [{"name": "Andersen J.", "reason": "Accidentare genunchi"}]},
    ]
    out = fs.parse_absences(groups)
    assert out == [
        {"side": "home", "player_name": "Norgaard C.", "reason": "nu joacă: Accidentare tendonul lui Ahile"},
        {"side": "away", "player_name": "Bobb O.", "reason": "nu joacă: Accidentare vintre"},
        {"side": "away", "player_name": "Andersen J.", "reason": "improbabil: Accidentare genunchi"},
    ]


def test_league_url():
    assert fs.league_url("anglia/premier-league", None, "rezultate") == \
        "https://www.flashscore.ro/fotbal/anglia/premier-league/rezultate/"
    assert fs.league_url("romania/superliga", "2025/2026", "rezultate") == \
        "https://www.flashscore.ro/fotbal/romania/superliga-2025-2026/rezultate/"


def test_current_season():
    assert current_season(date(2026, 12, 5)) == "2026/2027"
    assert current_season(date(2027, 3, 1)) == "2026/2027"


def test_needs_work_is_resumable():
    m = fs.ListedMatch("a", "u", "h", "w", None, finished=True, home_goals=1, away_goals=0)
    assert needs_work(m, None, False)
    assert not needs_work(m, {"stats_collected_at": "2026-12-05"}, False)
    assert needs_work(m, {"stats_collected_at": None}, False)  # era programat, acum e terminat
    assert needs_work(m, {"stats_collected_at": "2026-12-05"}, True)


def test_run_status():
    assert run_status({"a": {"noi": 3, "erori": 0}}) == "ok"
    assert run_status({"a": {"noi": 10, "erori": 1}}) == "partial"
    assert run_status({"a": {"in_lista": 0, "noi": 0, "erori": 1}}) == "esuat"
