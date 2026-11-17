"""엔트리 예상 승률 전용 모델. 랭킹 점수·월별 이력은 건드리지 않는다(staruniv_ranking과 별도).

선수 실력 + 선수별 종족전 성향(세 값 평균 0) + 맵별 종족 상성을 함께 맞춘다.
prior 폭(MATCHUP_SIGMA·MAP_RACE_SIGMA)은 시간순 재현으로 골랐고, 상대전적·개인 맵 승률은 따로 더하지 않는다.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
from scipy.optimize import minimize
from scipy.sparse import coo_matrix
from scipy.special import expit

from processors import staruniv_ranking as model

MODEL_VERSION = "joint-map-v1"
MATCHUP_SIGMA = 0.25
MAP_RACE_SIGMA = 0.30
# 최근 폼의 출발점: 티어 평균에 장기(반감기 1.5년) 편차의 이만큼을 더한다. 요즘 경기가 적은 선수가 티어 평균으로만
# 놓이지 않는다. 되돌려 시험(ranking_backtest --variant P)으로 골랐다.
LONG_TERM_SHARE = 0.8
SIGMA_FORM = 0.9  # 최근 폼 편차의 prior 폭(랭킹의 SIGMA_DELTA와 따로 고른다)


def fit_prediction(store, tier_rows, as_of):
    rows = [r for r in store["rows"] if str(r[1]) <= as_of.isoformat()]
    players = model.build_index(dict(store, rows=rows), tier_rows, include_unlisted=True)["players"]
    ladders = model.load_ladders(tier_rows, players)
    tpos = {t: i for i, t in enumerate([*model.TIER_ORDER, model.UNRANKED])}
    return fit_joint(model.MatchTable(rows, store["cats"], players, ladders, tpos), as_of, tpos)


def fit_joint(table, as_of, tpos):
    """as_of까지의 경기로 선수·종족전·맵을 함께 맞춘다."""
    first = model.fit_as_of(table, as_of, tpos, race_mode="cycle")
    order, ti, races = first["order"], first["tier_idx"], first["races"]
    lam = np.where(ti == tpos[model.UNRANKED], first["lam"], 1 / SIGMA_FORM**2)
    levels, race, fitted = first["levels"], first["race"], first["fitted"]
    n = len(order)
    start = levels[ti] + LONG_TERM_SHARE * np.where(ti == tpos[model.UNRANKED], 0.0, first["long_delta"])
    # 두 선수 모두 1차에서 맞춘 경기를 (승자, 패자, 맵)으로 접는다. 맵을 모르면 -1
    at = np.full(len(table.ids), -1)
    at[first["nodes"][fitted]] = np.flatnonzero(fitted)
    use = np.flatnonzero((at[table.win] >= 0) & (at[table.lose] >= 0))
    maps = sorted({table.map_ids[k] for k in use} - {None})
    map_pos = {v: i for i, v in enumerate(maps)}
    games = np.stack([at[table.win[use]], at[table.lose[use]], [map_pos.get(table.map_ids[k], -1) for k in use]])
    (wi, li, mi), group = np.unique(games, axis=1, return_inverse=True)
    weights = np.bincount(group.ravel(), table.decay(use, as_of, model.HALF_LIFE_DAYS), len(wi))
    ri, rs = model.race_terms(races, wi, li)
    codes = np.array([model.RACES.index(r) if r in model.RACES else -1 for r in races])
    rowidx = np.arange(len(wi))
    rr = []
    cc = []
    vv = []

    def add(r, c, v):
        rr.append(r)
        cc.append(c)
        vv.append(np.broadcast_to(v, r.shape))

    add(rowidx, wi, 1.0)
    add(rowidx, li, -1.0)
    good = (codes[wi] >= 0) & (codes[li] >= 0)
    r = rowidx[good]
    a = wi[good]
    b = li[good]
    for k in range(3):
        add(r, n + a * 3 + k, (codes[b] == k).astype(float) - 1 / 3)
        add(r, n + b * 3 + k, -(codes[a] == k).astype(float) + 1 / 3)
    good = (mi >= 0) & (rs != 0)
    add(rowidx[good], n * 4 + mi[good] * 3 + ri[good], rs[good])
    precision = np.array(list(lam) + [1 / MATCHUP_SIGMA**2] * (n * 3) + [1 / MAP_RACE_SIGMA**2] * (len(maps) * 3))
    design = coo_matrix(
        (np.concatenate(vv), (np.concatenate(rr), np.concatenate(cc))),
        shape=(len(wi), len(precision)),
    ).tocsr()
    base = start[wi] - start[li] + rs * race[ri]

    def objective(x):
        diff = base + design @ x
        loss = np.dot(weights, np.logaddexp(0, -diff)) + 0.5 * np.dot(precision, x * x)
        grad = design.T @ (-weights * expit(-diff)) + precision * x
        return float(loss), grad

    result = minimize(
        objective,
        np.zeros(len(precision)),
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": 20000, "ftol": 1e-12, "gtol": 1e-7},
    )
    model.accept_solution(result, "승률 전용 종족·맵 공동학습")
    effects = result.x[n : n * 4].reshape(n, 3)
    effects = effects - effects.mean(axis=1, keepdims=True)
    return {
        "order": order,
        "nodes": first["nodes"],
        "fitted": fitted,
        "races": races,
        "levels": levels,
        "race": race,
        "theta": start + result.x[:n],
        "effects": effects,
        "maps": maps,
        "map_effects": result.x[n * 4 :].reshape(-1, 3),
    }


def build_prediction_model(store, tier_rows, ranking_index, map_rows):
    as_of = dt.date.fromisoformat(ranking_index["ranking"]["asOf"])
    fit = fit_prediction(store, tier_rows, as_of)
    scale = model.SCORE_SCALE
    public = []
    for k, pid in enumerate(fit["order"]):
        if not fit["fitted"][k]:
            continue
        rank_player = ranking_index["players"].get(pid) or {}
        public.append(
            [
                int(pid),
                round(float(fit["theta"][k]) * scale + model.SCORE_BASE, 1),
                {r: round(float(fit["effects"][k, j]) * scale, 3) for j, r in enumerate(model.RACES)},
                fit["races"][k],
                rank_player.get("k"),
            ]
        )
    names = {int(r["map_id"]): str(r["name"]) for r in map_rows if r.get("name")}
    return {
        "as_of": as_of.isoformat(),
        "model_version": MODEL_VERSION,
        "half_life_days": model.HALF_LIFE_DAYS,
        "tier_counts": ranking_index["ranking"]["tierCounts"],
        "tier_levels": {
            t: round(float(fit["levels"][k]) * scale + model.SCORE_BASE, 1) for k, t in enumerate(model.TIER_ORDER)
        },
        "race_matchup": {p: round(float(fit["race"][k]) * scale, 1) for k, p in enumerate(model.RACE_PAIRS)},
        "map_matchup": {
            names[mid]: {p: round(float(fit["map_effects"][k, j]) * scale, 3) for j, p in enumerate(model.RACE_PAIRS)}
            for k, mid in enumerate(fit["maps"])
            if mid in names
        },
        "ratings": {
            "c": ["elo_id", "rating", "matchup_effects", "race", "tier_rank"],
            "r": public,
        },
    }
