"""
stride1_timing.py
==================
Card I1 — stride-1 scoring timing (Annex D0 stage to project for I1).

Times the full stride-1 scoring pipeline on P-1 and C-1, with each stream's
own retained 1-D autoencoder state (p1_autoencoder.pt / c1_autoencoder.pt)
and all three classical controls (IsolationForest, PCA, Trivial), using
test-shaped inputs (the test sensor stream). NO test labels are loaded and NO
test metric is computed — this is a timing only.

Pipeline timed (per stream, per model):
  1. Window construction  — stride-1, 256-step windows, with right-edge
     replication padding so there is one window per test point (full workload,
     including padding). Window count = T_test.
  2. Inference            — forward pass (neural) / feature extraction +
     detector scoring (classical).
  3. Reduction            — neural: mean reconstruction error AT each test
     point's position across covering windows; classical: mean window score
     over covering windows (matches corrected cal-scoring logic).

The old proxy figure (OPSSAT 1d_autoencoder.pt) is kept, labelled as proxy.

Output: results/stride1_timing.txt  (and a 24-hour programme projection).

Run from project root:
    source .venv/bin/activate
    python3 scripts/stride1_timing.py
"""

import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from scipy.stats import linregress
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest

# ── Constants ────────────────────────────────────────────────────────────────
SEED   = 22
WINDOW = 256
TRAIN_STRIDE = 64
BATCH  = 32

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))
from config import DATA_ROOT
DATA = DATA_ROOT
OUT  = ROOT / "results"
OUT.mkdir(exist_ok=True)

np.random.seed(SEED)
torch.manual_seed(SEED)


# ── 1-D autoencoder architecture (matches week4_smap_msl.py) ─────────────────
class Conv1dAutoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(1, 16, kernel_size=3, padding=1), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(16, 32, kernel_size=3, padding=1), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(32, 16, kernel_size=3, padding=1), nn.ReLU(),
        )
        self.decoder = nn.Sequential(
            nn.Conv1d(16, 32, kernel_size=3, padding=1), nn.ReLU(),
            nn.Upsample(scale_factor=2, mode="nearest"),
            nn.Conv1d(32, 16, kernel_size=3, padding=1), nn.ReLU(),
            nn.Upsample(scale_factor=2, mode="nearest"),
            nn.Conv1d(16, 1, kernel_size=3, padding=1),
        )

    def forward(self, x):
        return self.decoder(self.encoder(x))


# ── feature vector for the classical controls (matches run_baselines.py) ──────
def feature_vector(values):
    v = np.asarray(values, dtype=np.float64)
    mean_v = float(np.mean(v)); std_v = float(np.std(v))
    min_v = float(np.min(v)); max_v = float(np.max(v))
    t = np.arange(len(v), dtype=np.float64)
    slope_v = float(linregress(t, v).slope) if len(v) >= 2 else 0.0
    lag1 = float(np.corrcoef(v[:-1], v[1:])[0, 1]) if (len(v) >= 3 and std_v > 0) else 0.0
    return np.array([mean_v, std_v, min_v, max_v, slope_v, lag1])


# ── window construction: one window per test point, right-edge padded ─────────
def build_windows_padded(series, window=WINDOW):
    """Return (T, window) array: window i covers test point i.
    Right-edge replication padding so T windows cover T points."""
    T = len(series)
    pad = window - 1
    padded = np.concatenate([series, np.full(pad, series[-1])])
    idx = np.arange(T)[:, None] + np.arange(window)[None, :]
    return padded[idx]


# ── neural reduction: at each point, mean error AT THAT POSITION across
#    all windows that cover it (matches corrected cal_point_mse_neural logic) ──
def neural_reduce_to_points(err_per_window, T, window=WINDOW):
    """
    err_per_window: (T, window) float — per-position reconstruction errors
                    for each of the T stride-1 windows (window s covers points
                    s..s+window-1; test point p is at position p-s inside window s).
    Returns (T,) float — mean error at each test-point position.
    """
    acc = np.zeros(T, dtype=np.float64)
    cnt = np.zeros(T, dtype=np.int64)
    for s in range(T):
        # window s covers positions s..s+window-1 (capped at T-1 by padding)
        w_end = min(s + window, T)
        for p in range(s, w_end):
            pos_in_win = p - s
            acc[p] += err_per_window[s, pos_in_win]
            cnt[p] += 1
    return acc / np.maximum(cnt, 1)


# ── classical reduction: mean window score over covering windows ──────────────
def classical_reduce_to_points(window_scores, T, window=WINDOW):
    """window_scores: (T,) one score per stride-1 window."""
    acc = np.zeros(T, dtype=np.float64)
    cnt = np.zeros(T, dtype=np.int64)
    for s, sc in enumerate(window_scores):
        acc[s:s + window] += sc
        cnt[s:s + window] += 1
    return acc / np.maximum(cnt, 1)


def time_neural(series_z, model):
    """Time neural stride-1 scoring using per-position reduction."""
    T = len(series_z)
    t0 = time.perf_counter()
    windows = build_windows_padded(series_z)   # (T, 256)
    t_construct = time.perf_counter() - t0

    t0 = time.perf_counter()
    model.eval()
    err_per_window = np.zeros((T, WINDOW), dtype=np.float32)
    with torch.no_grad():
        for i in range(0, T, BATCH):
            batch = torch.tensor(windows[i:i + BATCH, None, :], dtype=torch.float32)
            recon = model(batch)
            # Per-position squared error: (B, 256)
            err = ((recon - batch) ** 2).squeeze(1).numpy()
            err_per_window[i:i + len(err)] = err
    t_infer = time.perf_counter() - t0

    t0 = time.perf_counter()
    point_scores = neural_reduce_to_points(err_per_window, T)
    t_reduce = time.perf_counter() - t0
    _ = point_scores  # timing only; no metric computed

    return {
        "n_windows": T,
        "n_points": T,
        "construct_s": t_construct,
        "infer_s": t_infer,
        "reduce_s": t_reduce,
        "total_s": t_construct + t_infer + t_reduce,
    }


def time_classical_all(series, fit_arr):
    """Time all 3 classical controls' stride-1 scoring pipelines.
    Returns a dict keyed by control name."""
    T = len(series)

    # Fit on fit windows (stride 64, no tail) — fit cost reported separately.
    fit_vals = fit_arr
    fw_feats = []
    i = 0
    while i + WINDOW <= len(fit_vals):
        fw_feats.append(feature_vector(fit_vals[i:i + WINDOW]))
        i += TRAIN_STRIDE
    X_fit_raw = np.array(fw_feats)

    # Training-only median imputation and standardisation
    train_medians = {}
    for col_i, name in enumerate(["mean", "std", "min", "max", "slope", "lag1"]):
        col_vals = X_fit_raw[:, col_i]
        valid = col_vals[~np.isnan(col_vals)]
        train_medians[name] = float(np.median(valid)) if len(valid) > 0 else 0.0

    def impute_feats(X):
        X = X.copy()
        for col_i, name in enumerate(["mean", "std", "min", "max", "slope", "lag1"]):
            mask = np.isnan(X[:, col_i])
            X[mask, col_i] = train_medians[name]
        return X

    X_fit = impute_feats(X_fit_raw)
    fm, fs = X_fit.mean(axis=0), X_fit.std(axis=0); fs[fs == 0] = 1.0
    X_fit_z = (X_fit - fm) / fs

    # Fit all 3 controls
    t0 = time.perf_counter()
    iso = IsolationForest(n_estimators=100, random_state=SEED, n_jobs=1)
    iso.fit(X_fit_z)
    fit_s_iso = time.perf_counter() - t0

    t0 = time.perf_counter()
    pca_full = PCA(random_state=SEED).fit(X_fit_z)
    cumvar = np.cumsum(pca_full.explained_variance_ratio_)
    nc = int(np.searchsorted(cumvar, 0.95)) + 1
    nc = max(1, min(nc, X_fit_z.shape[1]))
    pca = PCA(n_components=nc, random_state=SEED).fit(X_fit_z)
    fit_s_pca = time.perf_counter() - t0

    # Trivial: no fit cost
    nom_mean = float(np.mean(X_fit[:, 0]))
    nom_std  = float(np.std(X_fit[:, 0])) or 1.0

    # Build windows and features (shared construction cost)
    t0 = time.perf_counter()
    windows = build_windows_padded(series)                        # (T, 256)
    feats_raw = np.array([feature_vector(w) for w in windows])   # (T, 6)
    feats = impute_feats(feats_raw)
    X_z = (feats - fm) / fs
    t_construct = time.perf_counter() - t0

    # IsoForest inference
    t0 = time.perf_counter()
    iso_scores = -iso.decision_function(X_z)
    t_infer_iso = time.perf_counter() - t0

    # PCA inference
    t0 = time.perf_counter()
    X_proj = pca.inverse_transform(pca.transform(X_z))
    pca_scores = np.mean((X_z - X_proj) ** 2, axis=1)
    t_infer_pca = time.perf_counter() - t0

    # Trivial inference
    t0 = time.perf_counter()
    triv_scores = np.abs((feats[:, 0] - nom_mean) / nom_std)
    t_infer_triv = time.perf_counter() - t0

    # Reduction (covering-window mean per point)
    t0 = time.perf_counter()
    _ = classical_reduce_to_points(iso_scores, T)
    t_reduce_iso = time.perf_counter() - t0

    t0 = time.perf_counter()
    _ = classical_reduce_to_points(pca_scores, T)
    t_reduce_pca = time.perf_counter() - t0

    t0 = time.perf_counter()
    _ = classical_reduce_to_points(triv_scores, T)
    t_reduce_triv = time.perf_counter() - t0

    return {
        "IsoForest": {
            "n_windows": T, "n_points": T,
            "construct_s": t_construct,
            "infer_s": t_infer_iso,
            "reduce_s": t_reduce_iso,
            "total_s": t_construct + t_infer_iso + t_reduce_iso,
            "fit_s": fit_s_iso,
        },
        "PCA": {
            "n_windows": T, "n_points": T,
            "construct_s": t_construct,
            "infer_s": t_infer_pca,
            "reduce_s": t_reduce_pca,
            "total_s": t_construct + t_infer_pca + t_reduce_pca,
            "fit_s": fit_s_pca,
        },
        "Trivial": {
            "n_windows": T, "n_points": T,
            "construct_s": t_construct,
            "infer_s": t_infer_triv,
            "reduce_s": t_reduce_triv,
            "total_s": t_construct + t_infer_triv + t_reduce_triv,
            "fit_s": 0.0,
        },
    }


# ── load proxy model (old OPSSAT weights — kept as proxy reference) ───────────
proxy_note = ""
proxy_model = Conv1dAutoencoder()
n_par = sum(p.numel() for p in proxy_model.parameters() if p.requires_grad)
proxy_pt = OUT / "1d_autoencoder.pt"
if proxy_pt.exists():
    try:
        sd = torch.load(proxy_pt, map_location="cpu", weights_only=True)
        proxy_model.load_state_dict(sd)
        proxy_note = (f"Loaded OPSSAT-AD 1-D autoencoder weights from {proxy_pt} "
                      f"({n_par:,} params). Used as PROXY reference only — these weights "
                      f"were trained on OPSSAT-AD nominal data, not on the stream. "
                      f"Proxy timing is kept for historical comparison only.")
    except Exception as e:
        proxy_note = (f"Could not load {proxy_pt} ({e}); proxy timing skipped.")
        proxy_model = None
else:
    proxy_note = f"{proxy_pt} not found; proxy timing skipped."
    proxy_model = None

# ── per-stream models (corrected: each stream's own retained state) ──────────
stream_model_paths = {
    "P-1": OUT / "p1_autoencoder.pt",
    "C-1": OUT / "c1_autoencoder.pt",
}

results = {}
for stream in ["P-1", "C-1"]:
    train_raw = np.load(DATA / f"SMAP_MSL_train_{stream}.npy")[:, 0].astype(np.float32)
    test_raw  = np.load(DATA / f"SMAP_MSL_test_{stream}.npy")[:, 0].astype(np.float32)
    T_train = len(train_raw); T_test = len(test_raw)
    fit_end = int(0.8 * T_train)
    fit_series = train_raw[:fit_end]
    mu, sig = float(fit_series.mean()), float(fit_series.std()); sig = sig or 1.0
    test_z = (test_raw - mu) / sig   # fit-standardised test input (no labels loaded)

    # Load stream's own retained state
    stream_model = Conv1dAutoencoder()
    pt_path = stream_model_paths[stream]
    model_note = ""
    if pt_path.exists():
        try:
            sd = torch.load(pt_path, map_location="cpu", weights_only=True)
            stream_model.load_state_dict(sd)
            model_note = f"Loaded stream state from {pt_path}"
        except Exception as e:
            model_note = f"Could not load {pt_path} ({e}); using random weights"
    else:
        model_note = f"{pt_path} not found; using random weights"

    neural = time_neural(test_z, stream_model)
    classical = time_classical_all(test_raw, fit_series)
    proxy_neural = time_neural(test_z, proxy_model) if proxy_model is not None else None

    results[stream] = {
        "T_test": T_test,
        "neural": neural,
        "classical": classical,
        "proxy_neural": proxy_neural,
        "model_note": model_note,
    }

# ── assemble report ──────────────────────────────────────────────────────────
lines = []
lines.append("=" * 72)
lines.append("Card I1 — Stride-1 Scoring Timing (Corrected)")
lines.append("Team 05  ·  seed = 22")
lines.append("=" * 72)
lines.append("")
lines.append("Models used:")
lines.append(f"  Stream models (corrected): p1_autoencoder.pt, c1_autoencoder.pt")
lines.append(f"  Proxy (kept for reference): {proxy_note}")
lines.append("")
lines.append("Neural reduction: mean reconstruction error AT each test-point's")
lines.append("  position across all windows covering it (matches corrected")
lines.append("  cal_point_mse_neural logic from week4_smap_msl.py).")
lines.append("Classical reduction: mean window score over covering windows")
lines.append("  (matches corrected cal_point_scores_classical logic).")
lines.append("No test labels loaded; no test metric computed.")
lines.append("")
for stream in ["P-1", "C-1"]:
    r = results[stream]
    lines.append("-" * 72)
    lines.append(f"Stream {stream}  (test steps = {r['T_test']})")
    lines.append(f"  Model: {r['model_note']}")
    lines.append("-" * 72)

    # Neural (stream model)
    d = r["neural"]
    lines.append(f"  [NEURAL — stream 1-D autoencoder ({stream})]")
    lines.append(f"    Window count          : {d['n_windows']}")
    lines.append(f"    Point scores          : {d['n_points']}")
    lines.append(f"    Construction time (s) : {d['construct_s']:.4f}")
    lines.append(f"    Inference time (s)    : {d['infer_s']:.4f}")
    lines.append(f"    Reduction time (s)    : {d['reduce_s']:.4f}")
    lines.append(f"    TOTAL (s)             : {d['total_s']:.4f}")

    # Neural (proxy)
    if r["proxy_neural"] is not None:
        dp = r["proxy_neural"]
        lines.append(f"  [NEURAL — PROXY (OPSSAT weights, for reference only)]")
        lines.append(f"    Construction time (s) : {dp['construct_s']:.4f}")
        lines.append(f"    Inference time (s)    : {dp['infer_s']:.4f}")
        lines.append(f"    Reduction time (s)    : {dp['reduce_s']:.4f}")
        lines.append(f"    TOTAL (s)             : {dp['total_s']:.4f}")

    # All 3 classical controls
    for ctrl_name, d in r["classical"].items():
        lines.append(f"  [CLASSICAL — {ctrl_name}]")
        lines.append(f"    Window count          : {d['n_windows']}")
        lines.append(f"    Point scores          : {d['n_points']}")
        lines.append(f"    Construction time (s) : {d['construct_s']:.4f}  "
                     f"(shared with other controls)")
        lines.append(f"    Inference time (s)    : {d['infer_s']:.4f}")
        lines.append(f"    Reduction time (s)    : {d['reduce_s']:.4f}")
        lines.append(f"    TOTAL (s)             : {d['total_s']:.4f}")
        lines.append(f"    [Fit on fit windows: {d['fit_s']:.4f} s, not in scoring total]")

lines.append("")
lines.append("=" * 72)
lines.append("Projection against the 24-hour budget")
lines.append("=" * 72)
neural_total = (results["P-1"]["neural"]["total_s"] +
                results["C-1"]["neural"]["total_s"])
classical_total = sum(
    results[s]["classical"]["IsoForest"]["total_s"] +
    results[s]["classical"]["PCA"]["total_s"] +
    results[s]["classical"]["Trivial"]["total_s"]
    for s in ["P-1", "C-1"]
)
stride1_total = neural_total + classical_total
lines.append(f"Measured stride-1 scoring (P-1 + C-1, neural + all 3 controls):")
lines.append(f"  P-1 neural            : {results['P-1']['neural']['total_s']:.4f} s")
lines.append(f"  C-1 neural            : {results['C-1']['neural']['total_s']:.4f} s")
for ctrl in ["IsoForest", "PCA", "Trivial"]:
    lines.append(f"  P-1 {ctrl:12s}    : {results['P-1']['classical'][ctrl]['total_s']:.4f} s")
    lines.append(f"  C-1 {ctrl:12s}    : {results['C-1']['classical'][ctrl]['total_s']:.4f} s")
lines.append(f"  stride-1 subtotal     : {stride1_total:.4f} s")

opssat_fits = {"1-D AE (R05)": 14.22, "2-D AE (R06)": 20.79,
               "Attention AE (R07)": 15.32}
stream_fit_full = {"P-1 1-D AE (R09, corrected)": 3.07,
                   "C-1 1-D AE (R10, corrected)": 1.83}
fit_total = sum(opssat_fits.values()) + sum(stream_fit_full.values())
lines.append("")
lines.append("Required neural fits (actual recorded elapsed, T05_I1_runlog.csv):")
for k, v in opssat_fits.items():
    lines.append(f"  {k}: {v:.2f} s")
for k, v in stream_fit_full.items():
    lines.append(f"  {k}: {v:.2f} s")
lines.append(f"  fit subtotal: {fit_total:.2f} s")

prog_elapsed = fit_total + stride1_total
hours = prog_elapsed / 3600.0
lines.append("")
lines.append(f"Programme projection (fits + stride-1 scoring):")
lines.append(f"  fits + stride-1 scoring = {fit_total:.2f} + {stride1_total:.4f} = {prog_elapsed:.2f} s")
lines.append(f"                           = {hours:.4f} h  ({100*prog_elapsed/86400:.4f}% of 24 h)")
lines.append(f"  24 h budget = 86400 s; margin = {86400 - prog_elapsed:.0f} s")
lines.append("")
lines.append("No test labels were loaded and no test metric was computed for this timing.")
lines.append("=" * 72)

out_path = OUT / "stride1_timing.txt"
with open(out_path, "w") as f:
    f.write("\n".join(lines) + "\n")

print("\n".join(lines))
print(f"\nSaved to: {out_path}")
