"""Helpers specific to the web export: figuring out "this week", naming playoff rounds,
and scoring how the model's own picks have done so far this season.
"""
from __future__ import annotations

import pandas as pd

from nfl_predictor import features, labels, model
from nfl_predictor.predict_core import predict_games

ROUND_NAMES = {"WC": "Wild Card", "DIV": "Divisional", "CON": "Conference Championships", "SB": "Super Bowl"}
# Night and evening kickoffs on any day: TNF/SNF/MNF plus late-season Saturday, Wednesday,
# Friday and holiday-night games. Sunday 4:25 and afternoon holiday games stay out.
PRIME_TIME_FROM = "17:00"  # ET, as nflverse lists gametime


def current_season_week(schedules: pd.DataFrame, season: int) -> int | None:
    """The earliest week (regular season or playoffs) that still has an unplayed game.
    Returns None once every scheduled game in the season is complete."""
    games = schedules[schedules["season"] == season]
    # An unscored game more than a week old was cancelled (e.g. BUF@CIN, 2022 Wk 17), not upcoming.
    recent = pd.to_datetime(games["gameday"]) >= pd.Timestamp.today().normalize() - pd.Timedelta(days=7)
    incomplete = games[(games["home_score"].isna() | games["away_score"].isna()) & recent]
    if incomplete.empty:
        return None
    return int(incomplete["week"].min())


def week_label(week_games: pd.DataFrame, week: int) -> str:
    """'Week 7' in the regular season, the round's name in the playoffs."""
    kind = week_games["game_type"].iloc[0] if len(week_games) else "REG"
    return ROUND_NAMES.get(kind, f"Week {week}")


def is_prime_time(gametime: pd.Series) -> pd.Series:
    return gametime.fillna("").ge(PRIME_TIME_FROM)


def _record_str(wins: int, losses: int, pushes: int = 0) -> str:
    return f"{wins}-{losses}-{pushes}" if pushes else f"{wins}-{losses}"


def _grade(picks: pd.DataFrame) -> dict:
    """Straight-up and ATS record for completed games that already carry the live picks."""
    if picks.empty:
        return {"games_played": 0, "straight_up_record": "0-0", "straight_up_pct": None,
                "ats_record": "0-0", "ats_pct": None}

    # Ties grade neither side, so they sit in the record's third slot like ATS pushes.
    decided = picks[picks["home_margin"] != 0]
    su_correct = int(((decided["win_prob_home"] >= 0.5) == (decided["home_win"] == 1)).sum())
    su_total = len(decided)

    ats_games = picks[picks["push"].eq(False) & picks["home_cover"].notna() & picks["ats_pick"].ne("N/A")]
    ats_correct = int(((ats_games["ats_pick"] == "HOME") == (ats_games["home_cover"] == 1)).sum())
    ats_total = len(ats_games)
    return {
        "games_played": len(picks),
        "straight_up_record": _record_str(su_correct, su_total - su_correct, len(picks) - su_total),
        "straight_up_pct": round(su_correct / su_total, 3) if su_total else None,
        "ats_record": _record_str(ats_correct, ats_total - ats_correct, int(picks["push"].sum())),
        "ats_pct": round(ats_correct / ats_total, 3) if ats_total else None,
    }


def season_scorecard(models: model.Models, games: pd.DataFrame, season: int) -> dict:
    """Grade the live picks on every completed game this season (the same predict_games
    the cards use), overall and split into regular season, prime time and playoffs."""
    played = labels.add_labels(games[games["season"] == season])
    played = played[played["home_win"].notna() & played[features.FEATURE_COLS].notna().all(axis=1)]
    picks = predict_games(models, played) if len(played) else played

    is_reg = picks["game_type"] == "REG"
    return {
        **_grade(picks),
        "splits": {
            "regular_season": _grade(picks[is_reg]),
            "prime_time": _grade(picks[is_prime_time(picks["gametime"])]),
            "playoffs": _grade(picks[~is_reg]),
        },
    }
