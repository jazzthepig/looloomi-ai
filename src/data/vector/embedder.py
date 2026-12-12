"""
Asset Embedding Engine — CometCloud AI
========================================
Generates 18-dimensional feature vectors from CIS asset data.
Enables cosine similarity search, k-means clustering, and regime fingerprinting.

No external vector DB needed at 84-asset scale — all operations are in-memory
with Redis persistence. Sub-millisecond search, numpy-only clustering.

Vector dimensions — v1 (18, dims [0..17]) + v2 additions (7, dims [18..24]):
  [0]  F_score / 100            — Fundamental pillar (normalized)
  [1]  M_score / 100            — Momentum pillar
  [2]  O_score / 100            — On-chain / Risk-Adjusted pillar
  [3]  S_score / 100            — Sentiment pillar
  [4]  A_score / 100            — Alpha pillar
  [5]  cis_score / 100          — Total CIS
  [6]  log10(mcap) / 15         — Market cap (log-normalized, 15=~$1Q)
  [7]  clamp(chg_24h / 20, -1, 1)  — 24h price change
  [8]  clamp(chg_7d / 50, -1, 1)   — 7d price change
  [9]  clamp(chg_30d / 100, -1, 1) — 30d price change
  [10] min(vol_mcap_ratio * 10, 1) — Volume/MCap ratio
  [11] clamp(funding_rate * 1000, -1, 1)  — Futures funding rate (0.01%/8h = 0.1)
  [12] clamp(oi_mcap_ratio * 5, 0, 1)    — OI / MCap leverage ratio
  [13] (100 - ath_distance) / 100        — ATH proximity (1=at ATH, 0=80% below)
  [14] las / 100                          — Liquidity-Adjusted Score
  [15] confidence                         — Data confidence [0-1]
  [16] asset_class_encoded / 10          — Asset class category encoding
  [17] regime_alignment                  — Regime directional alignment [-1, 1]
  --- v2 (SCHEMA_VERSION=2, VECTOR_SCHEMA_SPEC §1.1; build-order #2, 2026-07-22) ---
  [18] d_F  = clamp(ΔF/50, -1, 1)  — 1-step pillar CHANGE (NaN if no prior)
  [19] d_M  = clamp(ΔM/50, -1, 1)
  [20] d_O  = clamp(ΔO/50, -1, 1)  — fast-state pillar; R63b stability premium
  [21] d_S  = clamp(ΔS/50, -1, 1)  — fast-state pillar; R63b stability premium
  [22] d_A  = clamp(ΔA/50, -1, 1)  — directional-change pillar (rising ⇒ better edge)
  [23] stability_O = clamp(std(O_window)/25, 0, 1)  — distance from the stable sweet spot
  [24] stability_S = clamp(std(S_window)/25, 0, 1)  — large ⇒ we sampled AFTER the reprice
  [25] edge_vol = clamp(std(edge_β_adj)/25, 0, 1)   — dispersion of realized β-adj edge (I5)
  [26] edge_p10 = clamp(p10(edge_β_adj)/25, -1, 1)  — LEFT TAIL, where the money is lost (R63)

Invariants (VECTOR_SCHEMA_SPEC §0):
  I1  Unmeasured is NaN, never 0. v2 dims are float('nan') when prior/history is absent;
      cosine_similarity SKIPS NaN dims and refuses below MIN_SHARED_DIMS shared coords.
  I2  Point-in-time. Deltas/stability use ONLY prior snapshots (data < t). The caller supplies
      PIT-ordered history; this module never reaches forward.
  I6  Versioned. v1 dims [0..17] are byte-for-byte unchanged; v2 appends [18..24]. Old (18-dim)
      and new (25-dim) vectors interoperate — similarity compares the shared leading prefix.
"""

import math
import json
import logging
from typing import Optional

import numpy as np

_logger = logging.getLogger(__name__)

# ── v2 schema constants (build-order #2) ─────────────────────────────────────
SCHEMA_VERSION   = 3   # v3 (2026-08-09): pillar dims 0..4 were identically zero in every stored vector; see pillar_of()
ASSET_DIMS_V1    = 18          # dims [0..17] — the original dense snapshot vector
ASSET_DIMS_V2    = 27          # + [18..24] deltas(5)+stability(2) + [25..26] risk moments(2)
#: 每一维叫什么 —— 唯一一份(12-10,S-995 补注 1)。前 18 个是 `/api/v1/cis/embeddings` 一直在用的写法;后 9 个对应上面文档的 [18..26]。
ASSET_DIM_LABELS = (
    "F/100", "M/100", "O/100", "S/100", "A/100", "CIS/100", "log_mcap/15", "chg_24h_norm", "chg_7d_norm", "chg_30d_norm",
    "vol_mcap", "funding_rate", "oi_mcap_ratio", "ath_proximity", "las/100", "confidence", "asset_class_enc", "regime_alignment",
    "d_F", "d_M", "d_O", "d_S", "d_A", "stability_O", "stability_S", "edge_vol", "edge_p10",
)
assert len(ASSET_DIM_LABELS) == ASSET_DIMS_V2, "标签的个数必须等于向量的维数"
_DELTA_NORM      = 50.0        # a 50-pt pillar swing ⇒ ±1 (pillar moves are usually small)
_STABILITY_NORM  = 25.0        # trailing std of 25 pillar-pts ⇒ 1.0 (very unstable)
_STABILITY_MIN_OBS = 3         # < this many window obs ⇒ NaN (I1), never a fabricated 0
_EDGE_VOL_NORM   = 25.0        # β-adj edge std of 25% ⇒ 1.0 (R63 category vol ~16-17)
_EDGE_P10_NORM   = 25.0        # β-adj edge p10 of -25% ⇒ -1.0 (catastrophic left tail)
_RISK_MIN_OBS    = 20          # < this many edge obs ⇒ NaN (I1); std/p10 need a sample
MIN_SHARED_DIMS  = 4           # cosine refuses below this many shared non-NaN coords (I1)
_NAN = float("nan")
_PILLAR_KEYS = ("F", "M", "O", "S", "A")


def _pillars_of(asset: dict) -> dict:
    """Extract {F,M,O,S,A} from any shape we carry: T1 (`pillars` dict), an already-extracted
    {F,M,O,S,A} dict (bare UPPERCASE), T2 (flat `f_score`…), or a history_db row (bare lowercase
    `f`/`m`/`o`/`s`/`a`). Each pillar resolved independently — a partial dict yields the pillars it
    has and None for the rest. Missing ⇒ None, never 0 (I1)."""
    p = asset.get("pillars") or {}
    out = {}
    for k in _PILLAR_KEYS:
        v = p.get(k)                          # T1 nested pillars dict
        if v is None:
            v = asset.get(k)                  # bare UPPERCASE (already-extracted pillar dict)
        if v is None:
            v = asset.get(f"{k.lower()}_score")  # T2 flat
        if v is None:
            # SOURCE-CONDITIONAL, and the only genuinely dangerous entry in this list.
            # Lowercase `f/m/o/s/a` is NOT universally the pillar (Jazz, 2026-08-09 —
            # "case sensitive啊，不同的东西"):
            #
            #   T2 / cis_provider  `"f": pillars["F"]`     → same quantity, safe
            #   history_db row     bare f/m/o/s/a           → the pillar, safe
            #   T1 engine payload  f = breakdown.*.score    → DIFFERENT quantity
            #
            # In a T1 payload BTC reads f=79.7 while pillars.F=50.0: the lowercase key
            # is the RAW sub-score that gets weighted into the total, not the pillar.
            # The nested lookup above runs first, so a well-formed T1 object resolves
            # correctly — this fallback only fires when `pillars` is absent, and then
            # the value's meaning depends on who produced the object.
            #
            # Same family as the L0 defect: one key name carrying different quantities
            # depending on the SOURCE. Recorded rather than "fixed", because collapsing
            # them would be the actual error — see test_lowercase_pillar_is_source_conditional.
            v = asset.get(k.lower())
        if v is None:
            v = asset.get(f"pillar_{k.lower()}")  # cis_scores column shape
        out[k] = None if v is None else float(v)
    return out


# THE FIFTH SHAPE, and why this list is now closed (2026-08-09).
#
# There were two "canonical" pillar resolvers — this one and `main.py::_pillar_of` —
# and each handled a shape the other missed:
#
#     shape                  _pillars_of   _pillar_of
#     pillars["F"]                ✓            ✓
#     asset["F"]  bare upper      ✓            ✗
#     asset["f"]  flat lower      ✓            ✓
#     asset["pillar_f"]           ✗            ✓      ← added above
#     asset["f_score"]            ✓            ✓
#
# Neither was wrong about the shapes it knew; both were incomplete, and each was
# written believing it was the tolerant one. `test_embedding_dims_carry_information`
# now pins that the two agree on every shape, so the next divergence fails CI rather
# than showing up as a column of zeros in a vector store six months later.


def pillar_deltas(current: dict, prior: Optional[dict]) -> list[float]:
    """[d_F, d_M, d_O, d_S, d_A] normalized 1-step pillar changes, NaN when unmeasurable (I1).

    `current`/`prior` are pillar dicts ({F,M,O,S,A}) or raw asset dicts (auto-extracted).
    NaN — never 0 — when there is no prior or a pillar is missing on either side. Imputing 0
    would assert "no change," a claim we did not measure.
    """
    if prior is None:
        return [_NAN] * 5
    cur = _pillars_of(current)   # canonical extractor handles every key shape, pillar-by-pillar
    pri = _pillars_of(prior)
    out = []
    for k in _PILLAR_KEYS:
        a, b = cur.get(k), pri.get(k)
        if a is None or b is None:
            out.append(_NAN)
        else:
            out.append(_clamp((float(a) - float(b)) / _DELTA_NORM, -1.0, 1.0))
    return out


def pillar_stability(history: Optional[list], keys: tuple = ("O", "S")) -> list[float]:
    """[stability_O, stability_S] = normalized trailing std over the PIT window, NaN if too few
    obs (I1). `history` is a list of pillar/asset dicts ordered oldest→newest, INCLUDING current.

    Large std ⇒ the pillar just moved a lot ⇒ we are sampling AFTER the market repriced (R63b:
    edge peaks when S/O are STABLE, degrades at both extremes). NaN below _STABILITY_MIN_OBS.
    """
    if not history or len(history) < _STABILITY_MIN_OBS:
        return [_NAN] * len(keys)
    norm_hist = [_pillars_of(h) for h in history]
    out = []
    for k in keys:
        vals = [float(h[k]) for h in norm_hist if h.get(k) is not None]
        if len(vals) < _STABILITY_MIN_OBS:
            out.append(_NAN)
        else:
            out.append(_clamp(float(np.std(vals)) / _STABILITY_NORM, 0.0, 1.0))
    return out


def edge_risk_moments(edge_history: Optional[list]) -> tuple[float, float]:
    """(edge_vol, edge_p10) — raw dispersion + 10th-percentile left tail of a β-adjusted edge series.

    I5: the mean is blind to where money is lost (R63: high S leaves the mean flat but widens vol and
    deepens the p10 tail). Returns (NaN, NaN) below _RISK_MIN_OBS — a std/percentile from a handful of
    points is noise, not risk. `edge_history` is a list of realized β-adjusted edges (%). Raw values;
    normalization happens in generate_embedding. (The live provider passes precomputed moments from the
    Supabase `asset_edge_moments` view instead of raw history — same numbers.)
    """
    if not edge_history:
        return (_NAN, _NAN)
    vals = [float(e) for e in edge_history if e is not None and e == e]
    if len(vals) < _RISK_MIN_OBS:
        return (_NAN, _NAN)
    vol = float(np.std(vals, ddof=1))
    p10 = float(np.percentile(vals, 10))
    return (vol, p10)

# Asset class → encoded float (preserves clustering: L1/L2/DeFi closer than RWA/TradFi)
_CLASS_ENC: dict[str, float] = {
    "L1":            1.0,
    "L2":            0.9,
    "DeFi":          0.7,
    "Infrastructure":0.6,
    "RWA":           0.4,
    "AI":            0.5,
    "Gaming":        0.3,
    "Memecoin":      0.2,
    "Crypto":        0.8,   # catch-all crypto
    "US Equity":     0.15,
    "US Bond":       0.05,
    "Commodity":     0.10,
    "FX":            0.08,
    "Real Estate":   0.12,
    "EM Equity":     0.18,
}

# Regime → directional bias encoding
_REGIME_ALIGN: dict[str, float] = {
    "Goldilocks":   1.0,
    "Risk-On":      0.75,
    "Easing":       0.60,
    "Neutral":      0.0,
    "Tightening":  -0.25,
    "Risk-Off":    -0.75,
    "Stagflation": -1.0,
}


def _clamp(val: float, lo: float, hi: float) -> float:
    """Clamp to [lo, hi], PRESERVING NaN.

    Python's min/max silently swallow NaN — `max(0.0, min(1.0, nan))` returns 1.0,
    because every comparison against NaN is False so the first argument survives.
    Without this guard an unmeasured market cap would clamp to 1.0, i.e. the
    *maximum* — an unknown presented as a trillion-dollar asset. That is worse
    than the fabricated 0 that I1 was written to prevent, and it is invisible:
    the vector looks perfectly well-formed. Verified before writing this
    (`max(0.0, min(1.0, nan)) == 1.0`), not assumed.
    """
    if val != val:      # NaN
        return val
    return max(lo, min(hi, val))


def generate_embedding(
    asset: dict,
    macro_regime: str = "Neutral",
    derivatives: dict | None = None,
    *,
    prior_pillars: dict | None = None,
    pillar_history: list | None = None,
    edge_moments: tuple | None = None,
    unmeasured_as_nan: bool = False,
) -> list[float]:
    """
    Generate the normalized feature vector for an asset — 18-dim (v1) or 27-dim (v2).

    v1 dims [0..17] are byte-for-byte unchanged (I6). When ANY v2 input (`prior_pillars`,
    `pillar_history`, `edge_moments`) is supplied, the full 9-dim v2 block [18..26] is appended:
    pillar deltas [18..22], O/S stability [23..24], edge risk moments [25..26]. The block is a
    FIXED length — whichever inputs are absent fill with float('nan') (I1: unmeasured is NaN, never
    0), and cosine_similarity skips NaN dims, so a v2 vector with an all-NaN tail ranks identically
    to the v1 vector.

    Parameters
    ----------
    asset : CIS asset dict (T1 or T2 shape)
    macro_regime : current macro regime string
    derivatives : {symbol: {funding_rate, oi_usd}} pre-fetched derivatives map
    prior_pillars : the asset's PIT-prior pillar snapshot {F,M,O,S,A} at t-1 (or None) — deltas
    pillar_history : list of PIT-ordered prior pillar/asset dicts INCLUDING current (or None) —
        oldest→newest; drives O/S trailing-std stability. Must contain only data ≤ t (I2).
    edge_moments : (edge_vol, edge_p10) raw β-adjusted-edge risk moments for this asset (or None) —
        the live provider reads these from the Supabase `asset_edge_moments` view. I5.
    """
    # Pillar scores. USE THE CANONICAL EXTRACTOR — it is defined 150 lines above in
    # this same file, handles all four key shapes, and its docstring already says
    # "Missing ⇒ None, never 0 (I1)".
    #
    # This block used to inline its own two-shape lookup:
    #     pillars.get("F") or asset.get("f_score", 0) or 0
    # The live builder emits the FLAT lowercase shape, which neither branch matched,
    # so `or 0` wrote five zeros. Measured 2026-08-09: all 58 stored vectors had
    # identical all-zero pillar blocks — the five CIS pillars contributed nothing to
    # the vector space ARCHITECTURE calls the geometric substrate.
    #
    # `or` is the second half of the bug: zero is a legitimate pillar score, so it
    # cannot also mean absent. _pillars_of returns None and we resolve it explicitly.
    pillars = asset.get("pillars") or {}
    _p = _pillars_of(asset)
    _missing = _NAN if unmeasured_as_nan else 0.0
    f_raw = _missing if _p["F"] is None else _p["F"]
    m_raw = _missing if _p["M"] is None else _p["M"]
    o_raw = _missing if _p["O"] is None else _p["O"]
    s_raw = _missing if _p["S"] is None else _p["S"]
    a_raw = _missing if _p["A"] is None else _p["A"]
    cis_raw = asset.get("cis_score") or asset.get("total_score") or asset.get("score") or 0

    # Market data
    sym       = (asset.get("symbol") or asset.get("asset_id") or "").upper()
    # `unmeasured_as_nan` exists for HISTORICAL backfill (M-WO-D1). The defaults
    # below (mcap 1e6, changes 0, volume 0, ath 50) are reasonable for the live
    # path, where a field is missing for one asset on one day. They are NOT
    # reasonable when replaying history from `cis_scores`, which carries no market
    # columns at all: every asset on every day would receive the SAME fabricated
    # constants in dims [6..10] and [13]. That does not merely lose information —
    # it pulls every historical vector artificially together, so any clustering or
    # style-rotation backtest would discover structure that is an artifact of the
    # fabrication. I1 exists precisely for this: unmeasured is NaN, never 0, and
    # cosine_similarity already skips NaN dims.
    _missing = _NAN if unmeasured_as_nan else None
    def _num(*keys, default):
        for k in keys:
            v = asset.get(k)
            if v is not None:
                return float(v)
        return default if _missing is None else _missing

    mcap      = _num("market_cap", "mcap_usd", default=1e6)
    chg_24h   = _num("change_24h", "price_change_24h", default=0.0)
    chg_7d    = _num("change_7d",  "price_change_7d",  default=0.0)
    chg_30d   = _num("change_30d", "price_change_30d", default=0.0)
    vol_24h   = _num("volume_24h", default=0.0)
    ath_dist  = float(asset.get("ath_distance_pct") or pillars.get("ath_dist") or 50) \
        if not unmeasured_as_nan or (asset.get("ath_distance_pct") is not None
                                     or pillars.get("ath_dist") is not None) else _NAN
    las       = float(asset.get("las") or 0)
    conf      = float(asset.get("confidence") or 0.8)
    ac        = asset.get("asset_class") or "Crypto"

    # Derived. NaN must PROPAGATE rather than be swallowed: a ratio computed from
    # an unmeasured denominator is not 0, it is unknown, and `mcap > 0` is False
    # for NaN — which would have silently turned an unknown into a confident 0.
    log_mcap = _NAN if mcap != mcap else math.log10(max(mcap, 1e3)) / 15.0
    if mcap != mcap or vol_24h != vol_24h:
        vol_mcap = _NAN
    else:
        vol_mcap = (vol_24h / mcap) if mcap > 0 else 0

    # Derivatives features
    funding_rate = 0.0
    oi_mcap_ratio = 0.0
    if derivatives and sym in derivatives:
        d = derivatives[sym]
        funding_rate  = float(d.get("funding_rate") or 0)
        oi_usd        = float(d.get("open_interest_usd") or 0)
        if mcap > 0 and oi_usd > 0:
            oi_mcap_ratio = oi_usd / mcap

    vec = [
        _clamp(f_raw / 100,  0.0, 1.0),
        _clamp(m_raw / 100,  0.0, 1.0),
        _clamp(o_raw / 100,  0.0, 1.0),
        _clamp(s_raw / 100,  0.0, 1.0),
        _clamp(a_raw / 100,  0.0, 1.0),
        _clamp(cis_raw / 100, 0.0, 1.0),
        _clamp(log_mcap,     0.0, 1.0),
        _clamp(chg_24h / 20, -1.0, 1.0),
        _clamp(chg_7d  / 50, -1.0, 1.0),
        _clamp(chg_30d / 100,-1.0, 1.0),
        _clamp(vol_mcap * 10, 0.0, 1.0),
        _clamp(funding_rate * 1000, -1.0, 1.0),
        _clamp(oi_mcap_ratio * 5,   0.0, 1.0),
        _clamp((100 - ath_dist) / 100, 0.0, 1.0),
        _clamp(las / 100,    0.0, 1.0),
        _clamp(conf,         0.0, 1.0),
        _clamp(_CLASS_ENC.get(ac, 0.5), 0.0, 1.0),
        _REGIME_ALIGN.get(macro_regime, 0.0),
    ]

    # ── v2 append [18..26] — deltas + O/S stability + edge risk moments (fixed 9 dims; I1/I2/I5) ──
    if prior_pillars is not None or pillar_history is not None or edge_moments is not None:
        cur_pillars = {"F": f_raw, "M": m_raw, "O": o_raw, "S": s_raw, "A": a_raw}
        vec.extend(pillar_deltas(cur_pillars, prior_pillars))          # [18..22] d_F..d_A
        vec.extend(pillar_stability(pillar_history, keys=("O", "S")))  # [23..24] stability_O/S
        if edge_moments is not None:                                   # [25..26] edge_vol, edge_p10
            ev, ep = edge_moments
            vec.append(_NAN if ev is None or ev != ev else _clamp(float(ev) / _EDGE_VOL_NORM, 0.0, 1.0))
            vec.append(_NAN if ep is None or ep != ep else _clamp(float(ep) / _EDGE_P10_NORM, -1.0, 1.0))
        else:
            vec.extend([_NAN, _NAN])
    return vec


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """NaN-aware, length-tolerant cosine similarity in [−1, 1] (I1).

    - Compares only the shared leading prefix, so v1 (18-dim) and v2 (25-dim) vectors interoperate
      during rollout without a length crash.
    - Skips any coordinate that is NaN in EITHER vector (an unmeasured dim contributes nothing
      rather than poisoning the whole score).
    - Refuses (returns 0.0) below MIN_SHARED_DIMS shared measured coords — a confident number from
      one or two overlapping dims is noise, not similarity.
    """
    n = min(len(v1), len(v2))
    if n == 0:
        return 0.0
    a = np.asarray(v1[:n], dtype=np.float64)
    b = np.asarray(v2[:n], dtype=np.float64)
    mask = ~(np.isnan(a) | np.isnan(b))
    if int(mask.sum()) < MIN_SHARED_DIMS:
        return 0.0
    a, b = a[mask], b[mask]
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def find_similar(
    target_sym: str,
    embeddings: dict[str, list[float]],
    k: int = 5,
    exclude_same_class: bool = False,
    asset_classes: dict[str, str] | None = None,
) -> list[dict]:
    """
    Return top-k most similar assets to target_sym by cosine similarity.

    Parameters
    ----------
    target_sym : symbol to find neighbors for
    embeddings : {symbol: [18 floats]}
    k : number of neighbors (excluding target itself)
    exclude_same_class : if True, skip assets in same class (finds cross-class analogs)
    asset_classes : {symbol: class} for class filtering
    """
    target_vec = embeddings.get(target_sym.upper())
    if target_vec is None:
        return []

    target_class = (asset_classes or {}).get(target_sym.upper())
    results = []
    for sym, vec in embeddings.items():
        if sym == target_sym.upper():
            continue
        if exclude_same_class and asset_classes and asset_classes.get(sym) == target_class:
            continue
        sim = cosine_similarity(target_vec, vec)
        results.append({"symbol": sym, "similarity": round(sim, 4)})

    results.sort(key=lambda x: -x["similarity"])
    return results[:k]


def k_means_cluster(
    embeddings: dict[str, list[float]],
    k: int = 6,
    max_iter: int = 100,
    seed: int = 42,
) -> dict[int, list[str]]:
    """
    K-means clustering of asset embeddings.

    Returns {cluster_id: [symbol_list]}.
    Cluster 0 = centroid closest to (1,1,...,1) = highest-quality assets.
    """
    if len(embeddings) < k:
        k = max(1, len(embeddings))

    syms = list(embeddings.keys())
    # Length-align to the shared prefix (v1 18-dim and v2 25-dim vectors may coexist), then
    # impute NaN per column with the column mean — clustering needs dense rows, so unlike cosine
    # it cannot skip dims pairwise; NaN ⇒ "treat as the cohort-average on this axis" for geometry
    # only. Columns that are entirely NaN collapse to 0 (no information to cluster on).
    dim = min(len(embeddings[s]) for s in syms)
    X   = np.array([embeddings[s][:dim] for s in syms], dtype=np.float64)
    if np.isnan(X).any():
        col_mean = np.nanmean(np.where(np.isnan(X), np.nan, X), axis=0)
        col_mean = np.where(np.isnan(col_mean), 0.0, col_mean)
        X = np.where(np.isnan(X), col_mean, X)

    rng = np.random.default_rng(seed)
    # K-means++ initialization
    centers = [X[rng.integers(len(X))]]
    for _ in range(k - 1):
        dists = np.array([
            min(np.linalg.norm(x - c) ** 2 for c in centers)
            for x in X
        ])
        probs  = dists / dists.sum()
        idx    = rng.choice(len(X), p=probs)
        centers.append(X[idx])
    centers = np.stack(centers)

    labels = np.zeros(len(X), dtype=int)
    for _ in range(max_iter):
        # Assignment step
        dists  = np.stack([np.linalg.norm(X - c, axis=1) for c in centers], axis=1)
        new_lb = dists.argmin(axis=1)
        if np.array_equal(new_lb, labels):
            break
        labels = new_lb
        # Update step
        for j in range(k):
            mask = labels == j
            if mask.any():
                centers[j] = X[mask].mean(axis=0)

    result: dict[int, list[str]] = {j: [] for j in range(k)}
    for sym, lbl in zip(syms, labels):
        result[int(lbl)].append(sym)

    return result


def generate_regime_embedding(
    macro_pulse: dict,
    cis_universe: list[dict] | None = None,
) -> list[float]:
    """
    Generate a 12-dim regime fingerprint vector for the current macro state.
    Used for historical regime matching.

    Dimensions:
      [0]  BTC dominance / 100
      [1]  Fear & Greed / 100
      [2]  Global mcap (log) / 15
      [3]  avg_cis / 100
      [4]  pct_outperform (OUTPERFORM / total) / 100
      [5]  regime_alignment [-1, 1] (from _REGIME_ALIGN)
      [6]  top_sector_avg_cis / 100
      [7]  vol_regime_score / 10 (-1..1)
      [8]  btc_chg_7d / 50 [-1, 1]
      [9]  avg_funding_rate * 1000 [-1, 1]
      [10] defi_tvl_change / 50 [-1, 1]
      [11] avg_oi_mcap_ratio * 5 [0, 1]
    """
    regime   = macro_pulse.get("macro_regime", "Neutral")
    btc_dom  = float(macro_pulse.get("btc_dominance", 50) or 50) / 100
    fng      = float(macro_pulse.get("fear_greed_index", 50) or 50) / 100
    gcap     = float(macro_pulse.get("global_mcap_usd") or 1e12)
    log_gcap = math.log10(max(gcap, 1e9)) / 15
    reg_enc  = _REGIME_ALIGN.get(regime, 0.0)
    btc_chg  = float(macro_pulse.get("btc_change_7d") or 0) / 50

    # CIS universe aggregates
    avg_cis = 50.0
    pct_out = 0.5
    top_sec = 50.0
    if cis_universe:
        scores  = [a.get("cis_score") or a.get("score") or 0 for a in cis_universe]
        sigs    = [a.get("signal", "") for a in cis_universe]
        avg_cis = (sum(scores) / len(scores)) if scores else 50.0
        n_out   = sum(1 for s in sigs if "OUTPERFORM" in s)
        pct_out = n_out / len(sigs) if sigs else 0.5
        # Top sector
        from collections import defaultdict
        by_class: dict[str, list[float]] = defaultdict(list)
        for a in cis_universe:
            by_class[a.get("asset_class","Unknown")].append(a.get("cis_score") or a.get("score") or 0)
        top_sec = max((sum(v)/len(v) for v in by_class.values() if v), default=50.0)

    vec = [
        _clamp(btc_dom,    0.0, 1.0),
        _clamp(fng,        0.0, 1.0),
        _clamp(log_gcap,   0.0, 1.0),
        _clamp(avg_cis / 100, 0.0, 1.0),
        _clamp(pct_out,    0.0, 1.0),
        _clamp(reg_enc,   -1.0, 1.0),
        _clamp(top_sec / 100, 0.0, 1.0),
        0.0,   # vol_regime_score placeholder
        _clamp(btc_chg,  -1.0, 1.0),
        0.0,   # avg_funding_rate placeholder (filled by caller)
        0.0,   # defi_tvl_change placeholder
        0.0,   # avg_oi_mcap_ratio placeholder
    ]
    return vec


# ─────────────────────────────────────────────────────────────────────────────
# NaN-honesty helpers — ONE definition, for every writer (S-178, 2026-08-19)
# ─────────────────────────────────────────────────────────────────────────────
# WHY THESE MOVED HERE. `asset_embeddings_history` has two writers:
# scripts/backfill_embedding_history.py and the Mac-side daily push. The backfill
# computed measured_dims / source_completeness inline and filtered thin rows; the
# Mac push wrote neither and filtered nothing. Same table, one honest writer and
# one not — S-169's shape, and the reason the daily path would have quietly filled
# the table with vectors nobody could tell apart from complete ones.
#
# THE THRESHOLD IS 10, AND THAT NUMBER WAS ALMOST GOT WRONG. Minimax-A's migration
# plan proposed MIN_MEASURED_DIMS = 4, having read `MIN_SHARED_DIMS = 4` above —
# a DIFFERENT quantity (the point at which cosine refuses to compare two vectors).
# The write floor is 10 of 27, from backfill_embedding_history.py:64. Acked as
# written it would have given the two writers two thresholds, which is precisely
# the hole the shared helpers exist to close. He asked for the value to be
# confirmed rather than assuming his own reading — that instinct is what caught it.
#
# DELIBERATELY NOT INCLUDED: a `nan_honest: True` column. A field that can only
# ever be True carries no information; it is the always-on warning of S-105 in
# column form. `measured_dims` and `source_completeness` already say how honest a
# row is, in numbers a consumer can filter on.

MIN_MEASURED_DIMS = 10   # of ASSET_DIMS_V2 (27). Below this the row is not written.


def measured_dims(vec) -> int:
    """How many dims are actually measured. NaN != NaN is the test (I1)."""
    return sum(1 for x in vec if x == x)


def source_completeness(vec) -> float:
    """Measured fraction, 0..1. The number a consumer filters on when it wants
    stricter than the write floor."""
    n = len(vec) if vec is not None else 0
    return round(measured_dims(vec) / n, 3) if n else 0.0


def is_thin(vec) -> bool:
    """True ⇒ do not write. backfill_embedding_history.py:60 states the reason:
    'Writing it would put a mostly-NaN vector in the same table as a good one,
    and the next person to query the table would have no reason to suspect the
    difference.'"""
    return measured_dims(vec) < MIN_MEASURED_DIMS


def vec_to_pg_row(d, symbol, vec, asset_class=None, macro_regime=None,
                  price_source=None, provenance_note=None) -> dict:
    """The single serialisation of a vector into an asset_embeddings_history row.

    Every writer uses this. Two serialisation paths is how the two writers drifted
    in the first place.

    `vec` is stored as NULL in the pgvector column and authoritatively in
    `vec_full` jsonb: pgvector rejects NaN, and coercing NaN to 0.0 to satisfy it
    would turn 'unmeasured' into 'measured zero' — the exact I1 violation this
    whole layer exists to prevent.

    `schema_version` is read from the module constant, never passed in. A caller
    that can supply the version is a caller that can supply the wrong one.
    """
    return {
        "d": d,
        "symbol": str(symbol).upper(),
        "asset_class": asset_class,
        "macro_regime": macro_regime,
        "schema_version": SCHEMA_VERSION,
        "dims": len(vec),
        "vec": None,
        "vec_full": [None if x != x else round(x, 6) for x in vec],
        "measured_dims": measured_dims(vec),
        "source_completeness": source_completeness(vec),
        "price_source": price_source,
        "provenance_note": provenance_note,
    }
