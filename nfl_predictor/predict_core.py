"""Shared prediction logic used by both the CLI (predict.py) and the web
export (export_web.py) — kept in one place so the two can't drift apart.
"""
from __future__ import annotations

import pandas as pd

from nfl_predictor import data, features, model


def load_raw_inputs(season: int, refresh: bool = True) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(pbp, schedules, trades) covering `season` and the season before it."""
    pull_seasons = [season - 1, season]
    refresh_seasons = [season] if refresh else None
    schedules = data.load_schedules(pull_seasons, refresh_seasons=refresh_seasons)
    trades = data.load_trades(refresh=refresh)

    try:
        pbp = data.load_pbp(pull_seasons, refresh_seasons=refresh_seasons)
    except ValueError:
        # Target season's play-by-play doesn't exist yet (season hasn't
        # started); build_team_week_features still produces a row for the
        # target week via shrinkage to the prior season.
        pbp = data.load_pbp([season - 1])
    return pbp, schedules, trades


def load_features_for_season(season: int) -> pd.DataFrame:
    """Download fresh data and build game-level features for `season` (and the one before)."""
    pbp, schedules, trades = load_raw_inputs(season)
    team_week = features.build_team_week_features(pbp, trades, schedules)
    return features.build_game_features(team_week, schedules)


def _swapped(x: pd.DataFrame) -> pd.DataFrame:
    """The same games with home and away switched: what the model sees if the away team hosted."""
    out = x.copy()
    for c in features.STAT_COLS:
        out[f"home_{c}"], out[f"away_{c}"] = x[f"away_{c}"], x[f"home_{c}"]
    for c in ("rest_diff", "trade_diff", "spread_line"):
        if c in out:
            out[c] = -x[c]
    return out


def predict_games(models: model.Models, games: pd.DataFrame) -> pd.DataFrame:
    """Add win probability, predicted margin and the ATS pick to every row of `games`
    (rows must have features). The web cards, the CLI and the season scorecard all use this,
    so a graded pick is always the pick that was shown."""
    out = games.copy()
    x = out[features.FEATURE_COLS]
    out["win_prob_home"] = models.win_model.predict_proba(x)[:, 1]
    out["pred_margin_home"] = models.margin_model.predict(x)

    # The Super Bowl is on a neutral field: average both orientations so nobody gets home field.
    # Neutral-site regular-season games (London etc.) keep the listed home team, as in training.
    neutral = (out.get("location") == "Neutral") & (out["game_type"] != "REG")
    if neutral.any():
        xs = _swapped(x[neutral])
        out.loc[neutral, "win_prob_home"] = 0.5 * (out.loc[neutral, "win_prob_home"] + 1 - models.win_model.predict_proba(xs)[:, 1])
        out.loc[neutral, "pred_margin_home"] = 0.5 * (out.loc[neutral, "pred_margin_home"] - models.margin_model.predict(xs))

    out["ats_pick"] = "N/A"
    out["covers_by"] = float("nan")
    out["ats_cover_prob_home"] = float("nan")
    has_spread = out["spread_line"].notna()
    if has_spread.any():
        sub = out.loc[has_spread]

        # The live pick and its point margin both come from the margin model vs.
        # the spread, so the table is internally consistent (a positive "covers by"
        # always means the picked side is favored to cover, never the opposite).
        covers_by = sub["pred_margin_home"] - sub["spread_line"]
        out.loc[has_spread, "covers_by"] = covers_by
        out.loc[has_spread, "ats_pick"] = covers_by.apply(lambda v: "HOME" if v > 0 else "AWAY")

        # The dedicated logistic-regression ATS classifier's own probability is
        # still reported (as an independent cross-check, not the source of the pick).
        p_ats = models.ats_model.predict_proba(sub[model.ATS_FEATURE_COLS])[:, 1]
        sub_neutral = neutral[has_spread].to_numpy()
        if sub_neutral.any():
            xs = _swapped(sub.loc[sub_neutral, model.ATS_FEATURE_COLS])
            p_ats[sub_neutral] = 0.5 * (p_ats[sub_neutral] + 1 - models.ats_model.predict_proba(xs)[:, 1])
        out.loc[has_spread, "ats_cover_prob_home"] = p_ats

    return out


def predict_week(models: model.Models, games: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    """Return the prediction table for one week of `games` (from load_features_for_season),
    regular season or playoffs, sorted by home win probability descending. Raises SystemExit
    with a clear message if the week has no games or features can't be computed."""
    target = games[(games["season"] == season) & (games["week"] == week)]
    if target.empty:
        raise SystemExit(f"No games found for season={season}, week={week}.")

    missing = target[features.FEATURE_COLS].isna().any(axis=1)
    if missing.any():
        bad = target.loc[missing, ["home_team", "away_team"]]
        raise SystemExit(f"Missing features for: {bad.to_dict('records')} — run train.py first / check data availability.")

    return predict_games(models, target).sort_values("win_prob_home", ascending=False)
