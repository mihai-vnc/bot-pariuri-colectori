from jobs.istoric_verificare import render, summarize


def test_summarize_numara_pe_liga_si_sezon():
    rows = [
        {"league_id": 1, "season": "2025/2026", "status": "terminat", "stats_complete": True, "stats_collected_at": "x"},
        {"league_id": 1, "season": "2025/2026", "status": "terminat", "stats_complete": False, "stats_collected_at": "x"},
        {"league_id": 1, "season": "2025/2026", "status": "terminat", "stats_complete": False, "stats_collected_at": None},
        {"league_id": 1, "season": "2025/2026", "status": "amanat", "stats_complete": False, "stats_collected_at": None},
        {"league_id": 2, "season": "2025/2026", "status": "programat", "stats_complete": False, "stats_collected_at": None},
    ]
    s = summarize(rows, {1: "laliga", 2: "serie-a"})
    la = next(x for x in s if x["liga"] == "laliga")
    assert (la["total"], la["terminate"], la["complete"], la["necitite"], la["alte"]) == (4, 3, 1, 1, 1)
    assert abs(la["procent"] - 1 / 3) < 1e-9
    assert "laliga" in render(s) and "⚠️" in render(s)
