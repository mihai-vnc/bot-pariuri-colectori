"""Salvarea datelor Flashscore în tabelele din supabase/migrations (ligi, echipe, meciuri,
statistici, arbitri, absențe) și jurnalul rulărilor (job_runs, alerts).

`DryRunStore` are aceleași metode dar doar ține datele în memorie (pentru teste și
pentru rularea de probă din GitHub Actions, fără baza de date).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from collectors.flashscore import MatchDetails, TeamStats, referee_key
from db.supabase import Supabase


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def match_row(league_id: int, season: str, d: MatchDetails, home_id: int, away_id: int,
              referee_id: int | None) -> dict:
    return {
        "flashscore_id": d.flashscore_id,
        "league_id": league_id,
        "season": season,
        "round": d.round,
        "kickoff": d.kickoff.isoformat(),
        "home_team_id": home_id,
        "away_team_id": away_id,
        "referee_id": referee_id,
        "status": d.status,
        "home_goals": d.home_goals,
        "away_goals": d.away_goals,
        "updated_at": _now(),
    }


def stats_rows(match_id, home_id, away_id, home: TeamStats, away: TeamStats) -> list[dict]:
    cols = ("corners", "yellow_cards", "red_cards", "shots_total", "shots_on_target",
            "shots_off_target", "shots_blocked", "fouls", "crosses", "possession", "xg", "xgot")
    rows = []
    for team_id, is_home, st in ((home_id, True, home), (away_id, False, away)):
        row = {"match_id": match_id, "team_id": team_id, "is_home": is_home, "period": "total",
               "extra": st.extra}
        for c in cols:
            row[c] = st.columns.get(c)
        rows.append(row)
    return rows


class SupabaseStore:
    def __init__(self, db: Supabase | None = None):
        self.db = db or Supabase()
        self._teams: dict[str, int] = {}
        self._referees: dict[str, int] = {}

    # --- ligi și meciuri cunoscute --------------------------------------------
    def ensure_league(self, lg: dict) -> int:
        row = {k: lg[k] for k in ("code", "name", "country", "flashscore_path")}
        for k in ("pinnacle_league_id", "pinnacle_corners_league_id", "pinnacle_bookings_league_id", "kind"):
            if lg.get(k) is not None:
                row[k] = lg[k]
        return self.db.upsert("leagues", row, on_conflict="flashscore_path")[0]["id"]

    def known_matches(self, league_id: int, season: str) -> dict[str, dict]:
        """flashscore_id -> {id, status, stats_collected_at}, ca să sărim ce avem deja (reluabil)."""
        out, offset = {}, 0
        while True:
            rows = self.db.select("matches", {
                "select": "id,flashscore_id,status,stats_collected_at,details_collected_at,players_collected_at,kickoff",
                "league_id": f"eq.{league_id}", "season": f"eq.{season}",
                "order": "id", "limit": "1000", "offset": str(offset)})
            for r in rows:
                out[r["flashscore_id"]] = r
            if len(rows) < 1000:
                return out
            offset += 1000

    # --- echipe, arbitri -----------------------------------------------------
    def team_id(self, team: dict, country: str | None) -> int:
        fid = team["flashscore_id"]
        if fid not in self._teams:
            row = self.db.upsert("teams", {"name": team["name"], "flashscore_id": fid,
                                           "flashscore_slug": team["slug"], "country": country},
                                 on_conflict="flashscore_id")[0]
            self._teams[fid] = row["id"]
            self.db.upsert("team_aliases", {"team_id": row["id"], "source": "flashscore",
                                            "alias": team["name"]},
                           on_conflict="source,alias", returning=False, ignore_duplicates=True)
        return self._teams[fid]

    def referee_id(self, ref: dict | None) -> int | None:
        if not ref:
            return None
        key = referee_key(ref)
        if key not in self._referees:
            row = self.db.upsert("referees", {"name": key, "country": ref.get("country")},
                                 on_conflict="name")[0]
            self._referees[key] = row["id"]
        return self._referees[key]

    # --- salvare -------------------------------------------------------------
    def save_match(self, league: dict, league_id: int, season: str, d: MatchDetails) -> int:
        home_id = self.team_id(d.home, league.get("country"))
        away_id = self.team_id(d.away, league.get("country"))
        row = match_row(league_id, season, d, home_id, away_id, self.referee_id(d.referee))
        return self.db.upsert("matches", row, on_conflict="flashscore_id")[0]["id"]

    def save_stats(self, match_id: int, d: MatchDetails, home: TeamStats | None,
                   away: TeamStats | None, complete: bool) -> None:
        if home is not None and away is not None:
            self.db.upsert("match_team_stats",
                           stats_rows(match_id, self._teams[d.home["flashscore_id"]],
                                      self._teams[d.away["flashscore_id"]], home, away),
                           on_conflict="match_id,is_home,period", returning=False)
        self.db.update("matches", {"id": f"eq.{match_id}"},
                       {"stats_complete": complete, "stats_collected_at": _now(), "updated_at": _now()})

    def save_absences(self, match_id: int, d: MatchDetails, absences: list[dict]) -> None:
        """Înlocuiește lista de absențe a meciului cu cea de acum (jucătorii reveniți dispar)."""
        self.db.delete("absences", {"match_id": f"eq.{match_id}"})
        rows, seen = [], set()
        for a in absences:
            team_id = self._teams[d.home["flashscore_id"] if a["side"] == "home" else d.away["flashscore_id"]]
            if (team_id, a["player_name"]) in seen:
                continue
            seen.add((team_id, a["player_name"]))
            rows.append({"match_id": match_id, "team_id": team_id,
                         "player_name": a["player_name"], "reason": a["reason"]})
        if rows:
            self.db.insert("absences", rows, returning=False)

    def save_extins(self, match_id: int, d: MatchDetails, ext: dict) -> None:
        """Câmpurile extinse ale unui meci terminat (evenimente, formații, cote, repriza 1). Înlocuiește ce era."""
        home_id = self._teams[d.home["flashscore_id"]]
        away_id = self._teams[d.away["flashscore_id"]]
        upd = {"details_collected_at": _now(), "updated_at": _now()}
        upd.update({k: v for k, v in (ext.get("info") or {}).items() if v is not None})
        fm = ext.get("formatii")
        if fm:
            upd.update({"home_formation": fm["formatii"][0], "away_formation": fm["formatii"][1],
                        "home_coach": fm["antrenori"][0], "away_coach": fm["antrenori"][1]})
        mid = {"match_id": match_id}
        if ext.get("evenimente") is not None:
            self.db.delete("match_events", {"match_id": f"eq.{match_id}"})
            rows = [{**mid, **e} for e in ext["evenimente"]]
            if rows:
                self.db.insert("match_events", rows, returning=False)
        if fm:
            self.db.delete("match_lineups", {"match_id": f"eq.{match_id}"})
            rows = [{**mid, **r} for r in fm["randuri"]]
            if rows:
                self.db.upsert("match_lineups", rows, on_conflict="match_id,is_home,role,player_name", returning=False)
        cote = (ext.get("cote") or []) + (ext.get("goluri") or [])
        if cote:
            self.db.upsert("match_ref_odds", [{**mid, **c, "read_at": _now()} for c in cote],
                           on_conflict="match_id,market,line,outcome", returning=False)
        r1 = ext.get("repriza1")
        if r1:
            rows = stats_rows(match_id, home_id, away_id, r1[0], r1[1])
            for r in rows:
                r["period"] = "r1"
            self.db.upsert("match_team_stats", rows, on_conflict="match_id,is_home,period", returning=False)
        self.db.update("matches", {"id": f"eq.{match_id}"}, upd)

    def save_jucatori(self, match_id: int, rows: list[dict]) -> None:
        """Statisticile pe jucători ale unui meci (înlocuiește ce era) și marchează meciul ca citit."""
        self.db.delete("match_player_stats", {"match_id": f"eq.{match_id}"})
        data = [{"match_id": match_id, **r} for r in rows]
        if data:
            self.db.insert("match_player_stats", data, returning=False)
        self.db.update("matches", {"id": f"eq.{match_id}"}, {"players_collected_at": _now()})

    # --- cote și evenimente la case ------------------------------------------
    def upcoming_matches(self, days: int, source: str = "superbet") -> list[dict]:
        """Meciurile programate în următoarele `days` zile, cu numele și aliasurile Superbet ale echipelor."""
        now = datetime.now(timezone.utc)
        rows = self.db.select("matches", {
            "select": "id,kickoff,home:teams!home_team_id(id,name),away:teams!away_team_id(id,name)",
            "status": "eq.programat", "kickoff": f"gte.{now.isoformat()}",
            "and": f"(kickoff.lte.{(now + timedelta(days=days)).isoformat()})",
            "order": "kickoff", "limit": "1000"})
        team_ids = sorted({r[k]["id"] for r in rows for k in ("home", "away")})
        aliases: dict[int, list[str]] = {}
        if team_ids:
            for a in self.db.select("team_aliases", {
                    "select": "team_id,alias", "source": f"eq.{source}",
                    "team_id": f"in.({','.join(map(str, team_ids))})"}):
                aliases.setdefault(a["team_id"], []).append(a["alias"])
        return [{"id": r["id"], "kickoff": datetime.fromisoformat(r["kickoff"]),
                 "home": r["home"]["name"], "away": r["away"]["name"],
                 "home_id": r["home"]["id"], "away_id": r["away"]["id"],
                 "home_aliases": aliases.get(r["home"]["id"], []),
                 "away_aliases": aliases.get(r["away"]["id"], [])} for r in rows]

    def save_bookmaker_event(self, source: str, ev, match: dict | None) -> None:
        self.db.upsert("bookmaker_events", {
            "source": source, "external_id": ev.event_id, "event_name": ev.name,
            "start_time": ev.kickoff.isoformat(), "match_id": match["id"] if match else None},
            on_conflict="source,external_id", returning=False)
        if match:  # numele potrivit se păstrează ca alias, ca data viitoare să fie sigur
            for team_id, alias in ((match["home_id"], ev.home), (match["away_id"], ev.away)):
                self.db.upsert("team_aliases", {"team_id": team_id, "source": source, "alias": alias},
                               on_conflict="source,alias", returning=False, ignore_duplicates=True)

    def save_odds(self, source: str, match_id: int, rows, run_id: int | None) -> None:
        """Inserează cotele citite acum (istoricul rămâne: fiecare citire are `read_at`)."""
        read_at = _now()
        data = [{"match_id": match_id, "source": source, "market": r.market, "line": r.line,
                 "side": r.side, "price": r.price, "counting_rule": r.counting_rule, "read_at": read_at, "run_id": run_id} for r in rows]
        for i in range(0, len(data), 500):
            self.db.insert("odds", data[i:i + 500], returning=False)

    # --- jurnal rulări (doar admin le vede) ----------------------------------
    def start_run(self, job: str, details: dict) -> int:
        return self.db.insert("job_runs", {"job": job, "details": details})[0]["id"]

    def finish_run(self, run_id: int, status: str, details: dict) -> None:
        self.db.update("job_runs", {"id": f"eq.{run_id}"},
                       {"status": status, "details": details, "finished_at": _now()})

    def alert(self, run_id: int | None, level: str, message: str) -> None:
        self.db.insert("alerts", {"run_id": run_id, "level": level, "message": message},
                       returning=False)


class DryRunStore:
    """Aceeași interfață, fără bază de date: totul rămâne în `self.data` (se poate scrie ca JSON)."""

    def __init__(self):
        self.data = {"leagues": [], "matches": [], "stats": [], "absences": [], "alerts": []}
        self._ids = 0

    def _next(self) -> int:
        self._ids += 1
        return self._ids

    def ensure_league(self, lg):
        self.data["leagues"].append(lg["code"])
        return self._next()

    def known_matches(self, league_id, season):
        return {}

    def save_match(self, league, league_id, season, d):
        mid = self._next()
        self.data["matches"].append({
            "id": mid, "liga": league["code"], "sezon": season, "flashscore_id": d.flashscore_id,
            "gazde": d.home, "oaspeti": d.away, "start": d.kickoff.isoformat(), "status": d.status,
            "scor": [d.home_goals, d.away_goals], "runda": d.round, "arbitru": d.referee})
        return mid

    def save_stats(self, match_id, d, home, away, complete):
        self.data["stats"].append({
            "match_id": match_id, "complete": complete,
            "gazde": home.columns if home else None, "oaspeti": away.columns if away else None,
            "extra_gazde": home.extra if home else None})

    def save_absences(self, match_id, d, absences):
        self.data["absences"].append({"match_id": match_id, "absente": absences})

    def save_jucatori(self, match_id, rows):
        self.data.setdefault("jucatori", []).append({"match_id": match_id, "jucatori": rows})

    def save_extins(self, match_id, d, ext):
        self.data.setdefault("extins", []).append({"match_id": match_id, "flashscore_id": d.flashscore_id, **ext})

    def upcoming_matches(self, days, source="superbet"):
        return []

    def save_bookmaker_event(self, source, ev, match):
        pass

    def save_odds(self, source, match_id, rows, run_id):
        pass

    def start_run(self, job, details):
        return 0

    def finish_run(self, run_id, status, details):
        self.data["run"] = {"status": status, "details": details}

    def alert(self, run_id, level, message):
        self.data["alerts"].append({"level": level, "message": message})
