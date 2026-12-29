"""Batch Bradley-Terry / Plackett-Luce fit behind your ranking (ranks.py). A port of Arbiter's scorer.

Every score is refit from everything said, so the answer doesn't depend on the order it was said in.

CRITICAL: a round is never scored as C(n,2) independent duels. That counts one judgement up to twice over and breaks
the uncertainty estimate: `decompose_ranking` makes the Plackett-Luce terms instead, and tests/test_recelo.py pins it.
"""

from __future__ import annotations

import math
from collections import namedtuple

import numpy as np

# -- scale constants ----------------------------------------------------------
# Display scale: a 4-point-per-band ladder (matches Rundown's existing S/A/B/C/D
# grade bands one-to-one, so an Elo score always sits in a familiar range).
ELO_PER_LOGIT = 400.0 / math.log(10.0)  # 173.72
ELO_BASE = 1000.0
DEFAULT_SEED_ELO = 1000.0

# Prior SD in logit units. Everything starts level but a placed video, which starts between its neighbours.
PRIOR_SD = 0.6

_MAX_ITERS = 300
_TOL = 1e-7
_DAMPING = 0.9  # under-relax the Newton step; diagonal-Newton ignores
                # off-diagonal coupling, so a full step can overshoot.

Fit = namedtuple('Fit', 'scores sigmas iterations converged')

def elo_to_logit(elo):
    return (float(elo) - ELO_BASE) / ELO_PER_LOGIT


def logit_to_elo(theta):
    return ELO_BASE + float(theta) * ELO_PER_LOGIT


def fit_scores(video_ids, seeds, pairs=(), sets=(), prior_sd=PRIOR_SD,
               max_iters=_MAX_ITERS, tol=_TOL):
    """Fit latent quality for every video.

    Args:
        video_ids: sequence of video ids, defining the index order.
        seeds:     parallel sequence of prior seed ELO values (float; use
                   DEFAULT_SEED_ELO for "no signal at all").
        pairs:     iterable of (winner_id, loser_id, is_tie).
        sets:      iterable of (winner_id, [member_ids]) Plackett-Luce top-1
                   picks - see decompose_ranking to build these from a ranking
                   round.
        prior_sd:  Gaussian prior SD in logit units.

    Returns:
        Fit(scores, sigmas, iterations, converged) where `scores` maps
        video_id -> Elo-scale score and `sigmas` maps video_id -> posterior
        SD, also on the Elo scale.
    """
    video_ids = list(video_ids)
    n = len(video_ids)
    if n == 0:
        return Fit({}, {}, 0, True)

    index = {vid: i for i, vid in enumerate(video_ids)}
    prior = np.array([elo_to_logit(s) for s in seeds], dtype=np.float64)
    lam = 1.0 / (prior_sd ** 2)

    # -- vectorise the pairwise observations ----------------------------------
    w_idx, l_idx, weights = [], [], []
    for winner_id, loser_id, is_tie in pairs:
        wi, li = index.get(winner_id), index.get(loser_id)
        if wi is None or li is None or wi == li:
            continue
        if is_tie:
            # A tie is half a win each way - two half-weight observations.
            w_idx.extend((wi, li)); l_idx.extend((li, wi)); weights.extend((0.5, 0.5))
        else:
            w_idx.append(wi); l_idx.append(li); weights.append(1.0)

    W = np.asarray(w_idx, dtype=np.intp)
    L = np.asarray(l_idx, dtype=np.intp)
    PW = np.asarray(weights, dtype=np.float64)

    # -- bucket the setwise observations by size for vectorised evaluation ---
    by_size = {}
    for winner_id, member_ids in sets:
        members = [index[m] for m in member_ids if m in index]
        wi = index.get(winner_id)
        if wi is None or wi not in members or len(members) < 2:
            continue
        # winner first so its column is always 0
        ordered = [wi] + [m for m in members if m != wi]
        by_size.setdefault(len(ordered), []).append(ordered)
    set_blocks = [np.asarray(rows, dtype=np.intp) for rows in by_size.values()]

    theta = prior.copy()
    converged = False
    it = 0
    for it in range(1, max_iters + 1):
        grad = -lam * (theta - prior)
        hess = np.full(n, lam, dtype=np.float64)  # stored as -H (positive)

        if W.size:
            d = theta[W] - theta[L]
            p = 1.0 / (1.0 + np.exp(-np.clip(d, -60.0, 60.0)))
            resid = PW * (1.0 - p)
            np.add.at(grad, W, resid)
            np.add.at(grad, L, -resid)
            info = PW * p * (1.0 - p)
            np.add.at(hess, W, info)
            np.add.at(hess, L, info)

        for block in set_blocks:
            th = theta[block]  # (n_sets, size)
            th = th - th.max(axis=1, keepdims=True)
            e = np.exp(th)
            sm = e / e.sum(axis=1, keepdims=True)
            g = -sm
            g[:, 0] += 1.0  # winner is column 0
            np.add.at(grad, block.ravel(), g.ravel())
            np.add.at(hess, block.ravel(), (sm * (1.0 - sm)).ravel())

        step = _DAMPING * (grad / hess)
        theta += step
        if np.max(np.abs(step)) < tol:
            converged = True
            break

    scores = {vid: logit_to_elo(theta[i]) for i, vid in enumerate(video_ids)}
    sig = 1.0 / np.sqrt(hess)
    sigmas = {vid: float(sig[i]) * ELO_PER_LOGIT for i, vid in enumerate(video_ids)}
    return Fit(scores, sigmas, it, converged)


# -- weak orderings ("rank these N", ties allowed) -----------------------------
#
# A full ranking is worth far more than a top-1 pick from the same set,
# because it pins down every relation instead of just the winner's. Total
# Fisher information at equal scores, summed over participants:
#
#     duel (2)                 0.500     1.0x
#     top-1 of 6                0.833     1.7x
#     full ranking of 6         3.550     7.1x
#     full ranking of 9         6.171    12.3x
#
# Ties are load-bearing, not a convenience: forcing a pick between two videos
# the user considers equal injects a coin flip into the data as if it were
# signal.

def decompose_ranking(tiers):
    """Turn a weak ordering into observations fit_scores already understands.

    `tiers` is a list of lists, best first; videos sharing a list are tied.
    Returns (sets, pairs) for `fit_scores`:

      * **sets** - Plackett-Luce top-1 choices from a SHRINKING pool. Each
        video in tier m is recorded as chosen from the pool of everyone in
        tier m and below. The last tier contributes nothing: there is nothing
        below it to have been preferred over.
      * **pairs** - one tie per pair inside a tier.

    DO NOT replace this with the obvious shortcut of emitting all C(n,2)
    ordered pairs as independent duels - see the module docstring's CRITICAL
    note. `test_all_pairs_shortcut_would_overstate` pins the trap.
    """
    tiers = [list(t) for t in tiers if t]
    sets, pairs = [], []

    pool = [v for tier in tiers for v in tier]
    for idx, tier in enumerate(tiers):
        if idx < len(tiers) - 1:
            for video in tier:
                sets.append((video, list(pool)))
            remaining = set(tier)
            pool = [v for v in pool if v not in remaining]
        for a in range(len(tier)):
            for b in range(a + 1, len(tier)):
                pairs.append((tier[a], tier[b], True))
    return sets, pairs
