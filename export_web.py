"""Generate the JSON the static site (docs/) reads:
  - docs/data/weeks.json                 manifest of available weeks
  - docs/data/predictions/{season}_wk{week}.json   one file per week, fetched on demand
  - docs/data/history.json               daily spread/win-prob snapshots per game (line movement)
  - docs/data/performance.json           backtest history + live season scorecard

Usage:
    python export_web.py
"""
from __future__ import annotations

import datetime as dt
import json
import traceback
from pathlib import Path

import nflreadpy as nfl
import pandas as pd

from nfl_predictor import data, model, season_sim, web
from nfl_predictor.predict_core import load_features_for_season, load_raw_inputs, predict_week

DOCS_DIR = Path(__file__).resolve().parent / "docs"
DATA_DIR = DOCS_DIR / "data"
WEEKS_DIR = DATA_DIR / "predictions"
BRACKETS_DIR = DATA_DIR / "brackets"
DATA_DIR.mkdir(parents=True, exist_ok=True)
WEEKS_DIR.mkdir(parents=True, exist_ok=True)


def _relative_luminance(hex_color: str) -> float:
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = lin(r), lin(g), lin(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _team_lookup() -> dict:
    teams = nfl.load_teams().to_pandas()
    lookup = {}
    for _, row in teams.iterrows():
        abbr = row.get("team_abbr")
        if not abbr:
            continue
        primary = row.get("team_color")
        secondary = row.get("team_color2")
        color = primary
        # Several teams' primary brand color (Steelers black, several teams'
        # navy) has too little contrast against our near-black page background
        # to read as a color bar at all — prefer the brighter official color.
        if primary and secondary:
            try:
                if _relative_luminance(primary) < 0.12 and _relative_luminance(secondary) > _relative_luminance(primary):
                    color = secondary
            except (ValueError, IndexError):
                pass
        # Every official color readable on the dark background, chosen one first —
        # charts that put several teams side by side use these to avoid lookalike lines.
        readable = []
        for c in (row.get(k) for k in ("team_color", "team_color2", "team_color3", "team_color4")):
            # Missing third/fourth colors come through as NaN, which is truthy.
            if not isinstance(c, str) or c == color:
                continue
            try:
                if _relative_luminance(c) >= 0.12:
                    readable.append(c)
            except (ValueError, IndexError):
                pass
        lookup[abbr] = {
            "name": row.get("team_name"),
            "color": color,
            "colors": [color, *readable] if color else readable,
            "conf": row.get("team_conf"),
            "division": row.get("team_division"),
        }
    return lookup


def _num(value):
    if value is None or pd.isna(value):
        return None
    return round(float(value), 3)


def _resolve_current_season() -> tuple[int, pd.DataFrame]:
    """Pick the season to show (this year, falling back to last year if this
    year's schedule has no games at all yet) and return its full schedule."""
    today = dt.date.today()
    candidates = [today.year - 1, today.year]
    schedules = data.load_schedules(candidates, refresh_seasons=candidates)
    for season in sorted(candidates, reverse=True):
        reg = schedules[(schedules["season"] == season) & (schedules["game_type"] == "REG")]
        if not reg.empty:
            return season, schedules
    return max(candidates), schedules


def _week_status(week_games: pd.DataFrame) -> str:
    final_count = (week_games["home_score"].notna() & week_games["away_score"].notna()).sum()
    total = len(week_games)
    if final_count == 0:
        return "upcoming"
    if final_count == total:
        return "final"
    return "live"


def build_week_payload(models: model.Models, season_games: pd.DataFrame, season: int, week: int, team_info: dict) -> dict:
    target = predict_week(models, season_games, season, week)
    target = target.sort_values(["gameday", "gametime"], na_position="last")
    target["prime_time"] = web.is_prime_time(target["gametime"])

    games = []
    for _, row in target.iterrows():
        games.append({
            "game_id": row.get("game_id"),
            "away_team": row["away_team"],
            "home_team": row["home_team"],
            "away_color": team_info.get(row["away_team"], {}).get("color"),
            "home_color": team_info.get(row["home_team"], {}).get("color"),
            "gameday": str(row["gameday"]) if pd.notna(row.get("gameday")) else None,
            "gametime": row.get("gametime"),
            "win_prob_home": _num(row["win_prob_home"]),
            "pred_margin_home": _num(row["pred_margin_home"]),
            "spread_line": _num(row["spread_line"]),
            "ats_pick": row["ats_pick"],
            "covers_by": _num(row["covers_by"]),
            "ats_cover_prob_home": _num(row.get("ats_cover_prob_home")),
            "home_score": _num(row.get("home_score")),
            "away_score": _num(row.get("away_score")),
            "final": bool(pd.notna(row.get("home_score")) and pd.notna(row.get("away_score"))),
            "prime_time": bool(row["prime_time"]),
            "detail": {
                "home_off_epa_play": _num(row.get("home_off_epa_play")),
                "away_off_epa_play": _num(row.get("away_off_epa_play")),
                "home_def_epa_play": _num(row.get("home_def_epa_play")),
                "away_def_epa_play": _num(row.get("away_def_epa_play")),
                "home_pace": _num(row.get("home_pace")),
                "away_pace": _num(row.get("away_pace")),
                "home_rest": _num(row.get("home_rest")),
                "away_rest": _num(row.get("away_rest")),
                "home_trade_activity": _num(row.get("home_trade_activity")),
                "away_trade_activity": _num(row.get("away_trade_activity")),
            },
        })

    return {
        "season": season,
        "week": week,
        "label": web.week_label(target, week),
        "last_updated": dt.datetime.now(dt.timezone.utc).isoformat(),
        "games": games,
    }


def update_history(history: dict, week_payload: dict) -> dict:
    """Pre-game snapshots only: anything taken on or after kickoff day isn't line movement."""
    today = dt.date.today().isoformat()
    for game in week_payload["games"]:
        gid, kickoff = game["game_id"], game["gameday"]
        if not gid:
            continue
        before_kickoff = kickoff is None or today < kickoff
        entries = [e for e in history.get(gid, []) if e["date"] != today and (kickoff is None or e["date"] < kickoff)]
        if before_kickoff:
            entries.append({
                "date": today,
                "spread_line": game["spread_line"],
                "win_prob_home": game["win_prob_home"],
            })
        if entries:
            history[gid] = sorted(entries, key=lambda e: e["date"])
        else:
            history.pop(gid, None)
    return history


def build_performance_payload(models: model.Models, season_games: pd.DataFrame, season: int) -> dict:
    backtest_path = model.MODELS_DIR / "backtest.json"
    backtest = json.loads(backtest_path.read_text()) if backtest_path.exists() else []

    scorecard = web.season_scorecard(models, season_games, season)

    return {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(),
        "backtest_by_season": backtest,
        "current_season": season,
        "current_season_scorecard": scorecard,
    }


def build_sim_payloads(models: model.Models, season: int, current_week: int, team_info: dict) -> tuple[dict, list[dict]]:
    """(lombardi race, the projected playoff bracket at every checkpoint, oldest first),
    all from the same Monte Carlo run."""
    # Week files above just refreshed the cache, so no need to re-download.
    pbp, schedules, trades = load_raw_inputs(season, refresh=False)
    reg = schedules[(schedules["season"] == season) & (schedules["game_type"] == "REG")]
    season_teams = sorted(set(reg["home_team"]) | set(reg["away_team"]))
    conf_meta = pd.DataFrame(
        {"conf": [team_info[t]["conf"] for t in season_teams],
         "division": [team_info[t]["division"] for t in season_teams]},
        index=season_teams,
    )

    race, checkpoints = season_sim.lombardi_race(models, pbp, trades, schedules, conf_meta, season, current_week)
    brackets = [season_sim.project_bracket(c, conf_meta) for c in checkpoints]

    generated = dt.datetime.now(dt.timezone.utc).isoformat()
    team_meta = {
        t: {"name": team_info[t]["name"], "color": team_info[t]["color"], "colors": team_info[t]["colors"]}
        for t in season_teams
    }
    for team, entry in race["teams"].items():
        entry.update(team_meta[team])
    return (
        {"season": season, "generated": generated, **race},
        [{"season": season, "generated": generated, "teams": team_meta, **b} for b in brackets],
    )


def main() -> None:
    models = model.Models.load()
    team_info = _team_lookup()
    season, schedules = _resolve_current_season()

    # Regular season and any playoff rounds already on the schedule (weeks 19-22).
    season_sched = schedules[schedules["season"] == season]
    weeks = sorted(season_sched["week"].unique().tolist())
    current_week = web.current_season_week(schedules, season)
    if current_week is None:
        current_week = weeks[-1]

    print(f"Season {season}: exporting {len(weeks)} weeks (current: week {current_week})")

    history_path = DATA_DIR / "history.json"
    history = json.loads(history_path.read_text()) if history_path.exists() else {}

    # One download + feature build shared by every week and the scorecard.
    season_games = load_features_for_season(season)

    week_meta = []
    for week in weeks:
        payload = build_week_payload(models, season_games, season, week, team_info)
        (WEEKS_DIR / f"{season}_wk{week}.json").write_text(json.dumps(payload, indent=2))
        history = update_history(history, payload)

        week_games_df = season_sched[season_sched["week"] == week]
        week_meta.append({"week": week, "label": payload["label"], "status": _week_status(week_games_df)})
        print(f"  {payload['label']:>24}: {len(payload['games'])} games ({week_meta[-1]['status']})")

    history_path.write_text(json.dumps(history, indent=2))

    weeks_manifest = {
        "season": season,
        "current_week": int(current_week),
        "weeks": week_meta,
    }
    (DATA_DIR / "weeks.json").write_text(json.dumps(weeks_manifest, indent=2))
    print(f"\nWrote manifest + {len(weeks)} week files to {WEEKS_DIR}")

    performance = build_performance_payload(models, season_games, season)
    (DATA_DIR / "performance.json").write_text(json.dumps(performance, indent=2))
    print(f"Wrote {DATA_DIR / 'performance.json'}")

    print("Simulating the season (Road to Lombardi + playoff bracket)...")
    try:
        lombardi, brackets = build_sim_payloads(models, season, int(current_week), team_info)
    except Exception:
        # The weekly picks above are the core of the site — don't let the season sim
        # block them from publishing. Keep last week's race/bracket files and flag the
        # failure as an error annotation on the Actions run.
        traceback.print_exc()
        print("::error title=Season simulation failed::Lombardi race and bracket were not updated; see log.")
        return
    (DATA_DIR / "lombardi.json").write_text(json.dumps(lombardi, indent=2))
    # One file per checkpoint for the Playoff Picture's week picker; bracket.json is the
    # latest one plus the index of the rest, so the page's first load is a single fetch.
    BRACKETS_DIR.mkdir(exist_ok=True)
    history = []
    for i, b in enumerate(brackets):
        name = f"{season}_{i:02d}.json"
        (BRACKETS_DIR / name).write_text(json.dumps(b))
        history.append({"label": b["as_of"], "file": name})
    (DATA_DIR / "bracket.json").write_text(json.dumps({**brackets[-1], "history": history}, indent=2))
    print(f"Wrote {DATA_DIR / 'lombardi.json'}, {DATA_DIR / 'bracket.json'} and {len(brackets)} files in {BRACKETS_DIR}")


if __name__ == "__main__":
    main()
