"""
fusion_corrected_eval.py
========================
Post-freeze bug-fix evaluation: fusion with the CORRECT IQR scale rule.

Annex D6: "median and interquartile range; use scale 1 if IQR=0"
The original week4_fusion.py used max(iqr, 1) which set scale=1 for
both components (since both IQRs < 1). The correct rule uses the actual
IQR when it is nonzero.

This script:
  - Loads saved model states (1d_autoencoder.pt, 2d_autoencoder.pt)
  - Scores the 254 nominal dev fragments and 529 test fragments
  - Applies the CORRECT IQR rule
  - Reports: corrected result beside the frozen result (F1=0.1875)
  - Does NOT retrain anything
  - Reports both results as required by Handout S14

Run from project root:
    source .venv/bin/activate
    python3 scripts/fusion_corrected_eval.py
"""

import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from scipy.signal import spectrogram as scipy_spectrogram
from sklearn.metrics import precision_recall_fscore_support
from torch.utils.data import DataLoader, Dataset

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DATA_ROOT

SEED = 22
torch.manual_seed(SEED)
np.random.seed(SEED)

ROOT    = Path(__file__).resolve().parent.parent
OUT     = ROOT / "results"

# ── Locked training standardisation (from fitting data, never changes) ──────
TRAIN_MEAN = 0.129194
TRAIN_STD  = 0.285037

# ── Frozen result for comparison ─────────────────────────────────────────────
FROZEN_F1 = 0.1875
FROZEN_P  = 0.8000
FROZEN_R  = 0.1062
FROZEN_THRESHOLD = 3.977751

print("=" * 60)
print("Post-freeze fusion re-evaluation (corrected IQR rule)")
print("=" * 60)

# =============================================================================
# 1. Load data and build split
# =============================================================================
df  = pd.read_csv(DATA_ROOT / "segments.csv")
dev = pd.read_csv(DATA_ROOT / "OPSSAT_nominal_dev_segments.csv")

df["segment"] = df["segment"].astype(str)
df["train"]   = df["train"].astype(str)
df["anomaly"] = df["anomaly"].astype(int)
dev_ids       = set(dev["segment"].astype(str))

frag = df.groupby("segment").agg(
    anomaly=("anomaly", "first"),
    train=("train",   "first"),
).reset_index()

nominal_fit_ids  = set(frag[(frag["anomaly"]==0) & (frag["train"]=="1") &
                            (~frag["segment"].isin(dev_ids))]["segment"])
test_nom_ids     = set(frag[(frag["train"]!="1") & (frag["anomaly"]==0)]["segment"])
test_anom_ids    = set(frag[(frag["train"]!="1") & (frag["anomaly"]==1)]["segment"])

def resample256(vals):
    v = np.asarray(vals, dtype=np.float32)
    if len(v) < 2: return None
    return np.interp(np.linspace(0,1,256), np.linspace(0,1,len(v)), v).astype(np.float32)

def load_frags(ids):
    out = []
    for sid in sorted(ids):
        v = df[df["segment"]==sid]["value"].astype(float).to_numpy()
        r = resample256(v)
        if r is not None: out.append(r)
    return np.stack(out)

X_dev  = load_frags(dev_ids)
X_tnom = load_frags(test_nom_ids)
X_tan  = load_frags(test_anom_ids)
X_test = np.concatenate([X_tnom, X_tan])
y_test = np.concatenate([np.zeros(len(X_tnom),int), np.ones(len(X_tan),int)])

X_dev_z  = (X_dev  - TRAIN_MEAN) / TRAIN_STD
X_test_z = (X_test - TRAIN_MEAN) / TRAIN_STD

print(f"Dev: {len(X_dev)} frags | Test: {len(X_test)} frags "
      f"({y_test.sum()} anom / {(y_test==0).sum()} nom)")

# =============================================================================
# 2. Define models (must match saved architectures exactly)
# =============================================================================
class Conv1dAutoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(1,16,3,padding=1), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(16,32,3,padding=1), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(32,16,3,padding=1), nn.ReLU())
        self.decoder = nn.Sequential(
            nn.Conv1d(16,32,3,padding=1), nn.ReLU(), nn.Upsample(scale_factor=2),
            nn.Conv1d(32,16,3,padding=1), nn.ReLU(), nn.Upsample(scale_factor=2),
            nn.Conv1d(16,1,3,padding=1))
    def forward(self, x): return self.decoder(self.encoder(x))

class SpectrogramAutoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv2d(1,16,3,padding=1), nn.ReLU(),
            nn.Conv2d(16,32,3,padding=1), nn.ReLU(),
            nn.Conv2d(32,16,3,padding=1), nn.ReLU())
        self.decoder = nn.Sequential(
            nn.Conv2d(16,32,3,padding=1), nn.ReLU(),
            nn.Conv2d(32,16,3,padding=1), nn.ReLU(),
            nn.Conv2d(16,1,3,padding=1))
    def forward(self, x): return self.decoder(self.encoder(x))

# =============================================================================
# 3. Load saved states
# =============================================================================
pt_1d = OUT / "1d_autoencoder.pt"
pt_2d = OUT / "2d_autoencoder.pt"

for pt in [pt_1d, pt_2d]:
    if not pt.exists():
        raise FileNotFoundError(f"Required model state missing: {pt}")

m1d = Conv1dAutoencoder()
m1d.load_state_dict(torch.load(pt_1d, map_location="cpu"))
m1d.eval()
print(f"Loaded 1-D AE from {pt_1d}")

m2d = SpectrogramAutoencoder()
m2d.load_state_dict(torch.load(pt_2d, map_location="cpu"))
m2d.eval()
print(f"Loaded 2-D AE from {pt_2d}")

# =============================================================================
# 4. Score fragments
# =============================================================================
NPERSEG, NOVERLAP, NFFT = 64, 32, 64

def to_spec(x):
    _, _, S = scipy_spectrogram(x, nperseg=NPERSEG, noverlap=NOVERLAP,
                                 nfft=NFFT, scaling="density", mode="magnitude")
    return np.log1p(S).astype(np.float32)

def score_1d(X):
    t = torch.tensor(X[:,None,:], dtype=torch.float32)
    with torch.no_grad():
        out = m1d(t)
        return ((out - t)**2).mean(dim=(1,2)).numpy()

def score_2d(X):
    imgs = np.stack([to_spec(x) for x in X])[:,None,:,:]
    t = torch.tensor(imgs, dtype=torch.float32)
    with torch.no_grad():
        out = m2d(t)
        return ((out - t)**2).mean(dim=(1,2,3)).numpy()

print("\nScoring fragments...")
t0 = time.perf_counter()
dev_s1d  = score_1d(X_dev_z)
dev_s2d  = score_2d(X_dev_z)
test_s1d = score_1d(X_test_z)
test_s2d = score_2d(X_test_z)
elapsed  = time.perf_counter() - t0
print(f"  Elapsed: {elapsed:.2f}s")

# =============================================================================
# 5. CORRECT IQR rule — use actual IQR, not max(iqr, 1)
# =============================================================================
print("\n" + "=" * 60)
print("CORRECT IQR rule (Annex D6: use scale 1 only if IQR=0)")
print("=" * 60)

med_1d = float(np.median(dev_s1d))
iqr_1d = float(np.percentile(dev_s1d,75) - np.percentile(dev_s1d,25))
scale_1d = iqr_1d if iqr_1d > 0 else 1.0

med_2d = float(np.median(dev_s2d))
iqr_2d = float(np.percentile(dev_s2d,75) - np.percentile(dev_s2d,25))
scale_2d = iqr_2d if iqr_2d > 0 else 1.0

print(f"  1-D : median={med_1d:.8f}  IQR={iqr_1d:.8f}  scale={scale_1d:.8f}")
print(f"  2-D : median={med_2d:.8f}  IQR={iqr_2d:.8f}  scale={scale_2d:.8f}")

# WRONG rule for comparison
wrong_scale_1d = max(iqr_1d, 1)
wrong_scale_2d = max(iqr_2d, 1)
print(f"\n  Wrong rule scales: 1-D={wrong_scale_1d}  2-D={wrong_scale_2d}")
print(f"  (max(IQR,1) forces scale=1 when IQR<1 — both IQRs are <1)")

# Fuse with correct rule
fused_dev  = 0.5*(dev_s1d  - med_1d)/scale_1d + 0.5*(dev_s2d  - med_2d)/scale_2d
fused_test = 0.5*(test_s1d - med_1d)/scale_1d + 0.5*(test_s2d - med_2d)/scale_2d

# Threshold: 99th percentile of dev (nominal-only)
threshold = float(np.percentile(fused_dev, 99))
dev_alarms = int((fused_dev >= threshold).sum())
print(f"\n  Corrected threshold (99th pctile dev): {threshold:.6f}")
print(f"  Dev alarm rate: {dev_alarms}/{len(fused_dev)} = "
      f"{100*dev_alarms/len(fused_dev):.2f}%")

# Test evaluation
pred = (fused_test >= threshold).astype(int)
p, r, f1, _ = precision_recall_fscore_support(
    y_test, pred, average="binary", zero_division=0)
tp = int(((pred==1) & (y_test==1)).sum())
fp = int(((pred==1) & (y_test==0)).sum())
tn = int(((pred==0) & (y_test==0)).sum())
fn = int(((pred==0) & (y_test==1)).sum())

print()
print("=" * 60)
print("RESULTS COMPARISON")
print("=" * 60)
print(f"{'':30s}  {'F1':>7}  {'P':>7}  {'R':>7}  {'TP':>4}  {'FP':>4}  {'TN':>4}  {'FN':>4}")
print("-" * 70)
print(f"{'Frozen (wrong scale=1)':30s}  {FROZEN_F1:7.4f}  {FROZEN_P:7.4f}  "
      f"{FROZEN_R:7.4f}  {12:>4}  {3:>4}  {413:>4}  {101:>4}")
print(f"{'Corrected (IQR scale)':30s}  {f1:7.4f}  {p:7.4f}  "
      f"{r:7.4f}  {tp:>4}  {fp:>4}  {tn:>4}  {fn:>4}")
print()
print(f"Support: {y_test.sum()} anomalous / {(y_test==0).sum()} nominal")
print(f"Threshold: {threshold:.6f}")
print(f"No test labels used for threshold selection.")

# =============================================================================
# 6. Save
# =============================================================================
lines = [
    "=" * 60,
    "Fusion — Corrected IQR rule (post-freeze fix)",
    "Team 05, Card I1",
    "=" * 60,
    "",
    "--- Bug fixed ---",
    "Wrong rule (max(iqr,1)): sets scale=1 for both components when IQR<1.",
    f"  1-D IQR={iqr_1d:.8f} → wrong scale=1, correct scale={scale_1d:.8f}",
    f"  2-D IQR={iqr_2d:.8f} → wrong scale=1, correct scale={scale_2d:.8f}",
    "",
    "--- Normalisation constants (dev-only, 254 nominal fragments) ---",
    f"  1-D median={med_1d:.8f}  IQR={iqr_1d:.8f}  scale={scale_1d:.8f}",
    f"  2-D median={med_2d:.8f}  IQR={iqr_2d:.8f}  scale={scale_2d:.8f}",
    "",
    "--- Calibration ---",
    f"  Threshold (99th pctile dev): {threshold:.6f}",
    f"  Dev alarm rate: {dev_alarms}/{len(fused_dev)} = "
    f"{100*dev_alarms/len(fused_dev):.2f}%",
    "",
    "--- Results comparison ---",
    f"  Frozen (wrong scale=1): F1={FROZEN_F1}  P={FROZEN_P}  R={FROZEN_R}  "
    f"TP=12  FP=3  TN=413  FN=101",
    f"  Corrected (IQR scale):  F1={f1:.4f}  P={p:.4f}  R={r:.4f}  "
    f"TP={tp}  FP={fp}  TN={tn}  FN={fn}",
    "",
    f"Support: {y_test.sum()} anomalous / {(y_test==0).sum()} nominal",
    "No test labels used for threshold selection.",
]

out_path = OUT / "fusion_corrected_results.txt"
out_path.write_text("\n".join(lines) + "\n")
print(f"\nSaved: {out_path}")
