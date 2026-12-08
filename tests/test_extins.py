from collectors.flashscore_extins import (parse_cote_1x2, parse_cote_goluri, parse_evenimente, parse_formatii,
                                          parse_info, tip_eveniment)


def test_info_stadion_si_spectatori():
    r = parse_info("ARBITRU:\nBarrott S.\n (Eng)\nSTADION:\nAmex Stadium\n (Brighton)\nCAPACITATE:\n31 876\nSPECTATORI:\n31 729")
    assert r == {"stadium": "Amex Stadium", "attendance": 31729}
    assert parse_info(None) == {"stadium": None, "attendance": None}


def test_cote_1x2():
    r = parse_cote_1x2(["1.85", "4.33", "3.50", "9.99"])
    assert [(x["outcome"], x["price"]) for x in r] == [("1", 1.85), ("X", 4.33), ("2", 3.5)]
    assert parse_cote_1x2(["-", "-", "-"]) == []
    assert parse_cote_1x2([]) == []


def test_evenimente_gol_cartonas_schimbare():
    r = parse_evenimente([
        {"period": "Repriza 1", "side": "away", "minute": "33'", "icon": "incidents-goal_soccer", "score": "0 - 1",
         "lines": ["33'", "0 - 1", "Dorgu P.", "(Fernandes B.)"]},
        {"period": "Repriza 1", "side": "away", "minute": "45+3'", "icon": "incidents-yellow-card", "score": None,
         "lines": ["45+3'", "Mainoo K.", "(Fault)"]},
        {"period": "Repriza 2", "side": "home", "minute": "46'", "icon": "incidents-substitution", "score": None,
         "lines": ["46'", "Minteh Y.", "De Cuyper M."]},
    ])
    gol, galben, sch = r
    assert (gol["event_type"], gol["minute"], gol["player"], gol["detail"], gol["score_away"]) == ("gol", 33, "Dorgu P.", "Fernandes B.", 1)
    assert (galben["event_type"], galben["minute"], galben["minute_extra"], galben["period"]) == ("galben", 45, 3, "r1")
    assert (sch["event_type"], sch["player"], sch["detail"], sch["side"]) == ("schimbare", "Minteh Y.", "ieșit: De Cuyper M.", "home")


def test_tip_eveniment():
    assert tip_eveniment("incidents-red-card") == "rosu"
    assert tip_eveniment("incidents-var") == "var"
    assert tip_eveniment(None) == "altele"


def _p(kind, *lines, name=None):
    return {"kind": kind, "name": name, "lines": list(lines)}


def test_formatii_titulari_note_indisponibili():
    raw = {
        "groups": [
            {"title": "Jucători înlocuiți", "items": [_p("wcl-lineupsParticipantsSubstitution-right", "Zirkzee J.", "6.3", "Fernandes B.", "74'")]},
            {"title": "Titulari", "items": [_p("wcl-lineupsParticipantGeneral-left", "1", "Verbruggen B.", "(P)", name="Verbruggen B."),
                                            _p("wcl-lineupsParticipantGeneral-right", "8", "Fernandes B.", "(C)", name="Fernandes B.")]},
            {"title": "Jucători înlocuiți", "items": [_p("wcl-lineupsParticipantsSubstitution-left", "Minteh Y.", "6.5", "De Cuyper M.", "46'")]},
            {"title": "Jucători indisponibili", "items": [_p("wcl-lineupsParticipantGeneral-left", "Mitoma K.", "Accidentare tendon", name="Mitoma K.")]},
            {"title": "Antrenori", "items": [_p("wcl-lineupsParticipantGeneral-left", "Hurzeler F.", name="Hurzeler F."),
                                            _p("wcl-lineupsParticipantGeneral-right", "Carrick M.", name="Carrick M.")]},
        ],
        "pitch": [["1", "Verbruggen", "6.3"], ["8", "Fernandes", "8.8"]],
        "text": "4 - 2 - 3 - 1\nFORMAŢIE\n4 - 2 - 3 - 1\nTITULARI",
    }
    r = parse_formatii(raw)
    by = {(x["is_home"], x["role"], x["player_name"]): x for x in r["randuri"]}
    gk = by[(True, "titular", "Verbruggen B.")]
    assert gk["is_goalkeeper"] and gk["shirt_number"] == 1 and gk["rating"] == 6.3
    cap = by[(False, "titular", "Fernandes B.")]
    assert cap["is_captain"] and cap["rating"] == 8.8
    assert cap["minute_change"] == 74 and cap["replaced_by"] == "Zirkzee J."
    assert by[(True, "rezerva", "Minteh Y.")]["minute_change"] == 46 and by[(True, "rezerva", "Minteh Y.")]["rating"] == 6.5
    assert by[(True, "titular", "Verbruggen B.")]["minute_change"] is None
    assert by[(True, "indisponibil", "Mitoma K.")]["reason"] == "Accidentare tendon"
    assert r["formatii"] == ("4-2-3-1", "4-2-3-1")
    assert r["antrenori"] == ("Hurzeler F.", "Carrick M.")


def test_cote_goluri_peste_sub():
    assert parse_cote_goluri({"text": "nimic util aici"}) == []
    txt = ("TOTAL\nPESTE\nSUB\n2.5\n1.80\n2.00\nCASĂ DE PARIURI\nTOTAL\nPESTE\nSUB\n2.25\n1.65\n2.20\nCASĂ DE PARIURI\n"
           "TOTAL\nPESTE\nSUB\n8.5\n51.00\n-\nCASĂ DE PARIURI")
    r = parse_cote_goluri({"text": txt})
    assert [(x["line"], x["outcome"], x["price"]) for x in r] == [
        (2.5, "peste", 1.8), (2.5, "sub", 2.0), (2.25, "peste", 1.65), (2.25, "sub", 2.2), (8.5, "peste", 51.0)]


def test_jucatori_coloane_dupa_antet():
    from collectors.flashscore_extins import parse_jucatori
    raw = {"head": ["TOATE", "Rating", "Total șuturi", "Goluri așteptate (xG)", "Pase reușite", "Atingeri",
                    "Atingeri în careul advers", "Driblinguri reușite", "Dueluri"],
           "rows": [[["Dorgu P.", "Aripă"], ["8.1"], ["3"], ["0.35"], ["14/18 (78%)"], ["30"], ["5"], ["0/2 (0%)"], ["10"]],
                    [["Lammens S.", "Portar"], ["7.3"], ["-"], ["-"], ["13/29 (45%)"], ["36"], ["-"], ["-"], ["-"]]]}
    a, b = parse_jucatori(raw)
    assert (a["player_name"], a["position"], a["rating"], a["shots_total"], a["xg"], a["touches_box"]) == \
        ("Dorgu P.", "Aripă", 8.1, 3, 0.35, 5)
    assert b["shots_total"] is None and b["xg"] is None and b["position"] == "Portar"
    assert a["extra"]["Pase reușite"] == "14/18 (78%)"
