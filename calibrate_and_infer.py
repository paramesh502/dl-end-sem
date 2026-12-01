"""
calibrate_and_infer.py
======================
Week 3 / Card I1 — Dev-set calibration check for the 1-D Autoencoder.

Loads the saved model and threshold from results/1d_autoencoder_results.txt,
applies the locked training-only standardisation (mean=0.129194, std=0.285037),
and computes the dev alarm rate on the 254 nominal dev fragments.

Does NOT score the test set.

Run from project root:
    source .venv/bin/activate
    python calibrate_and_infer.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader

# ─────────────────────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent


# ─────────────────────────────────────────────────────────────────────────────
# Conv1dAutoencoder — imported from scripts/week3_1d_autoencoder.py
# Architecture: Encoder has Conv1d(1→16,k=3,pad=1)+ReLU+MaxPool1d(2),
#   Conv1d(16→32,k=3,pad=1)+ReLU+MaxPool1d(2), Conv1d(32→16,k=3,pad=1)+ReLU
#   → bottleneck (batch,16,64); Decoder has Conv1d(16→32,k=3,pad=1)+ReLU+
#   Upsample(×2), Conv1d(32→16,k=3,pad=1)+ReLU+Upsample(×2),
#   Conv1d(16→1,k=3,pad=1); 6,353 trainable parameters, no Tanh, no stride-2 conv
# ─────────────────────────────────────────────────────────────────────────────
class Conv1dAutoencoder(nn.Module):
    """
    1-D Convolutional Autoencoder (architecture from scripts/week3_1d_autoencoder.py).

    Input  : (batch, 1, 256)
    Encoder:
        Conv1d(1→16, k=3, pad=1) + ReLU + MaxPool1d(2)   256→128
        Conv1d(16→32, k=3, pad=1) + ReLU + MaxPool1d(2)  128→64
        Conv1d(32→16, k=3, pad=1) + ReLU
                                     bottleneck: (batch, 16, 64)
    Decoder:
        Conv1d(16→32, k=3, pad=1) + ReLU + Upsample(×2)  64→128
        Conv1d(32→16, k=3, pad=1) + ReLU + Upsample(×2)  128→256
        Conv1d(16→1,  k=3, pad=1)
    Output : (batch, 1, 256)

    Trainable parameters: 6,353  (no Tanh, no stride-2 conv)
    """

    def __init__(self):
        super().__init__()

        self.encoder = nn.Sequential(
            nn.Conv1d(in_channels=1,  out_channels=16, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.MaxPool1d(kernel_size=2),

            nn.Conv1d(in_channels=16, out_channels=32, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.MaxPool1d(kernel_size=2),

            nn.Conv1d(in_channels=32, out_channels=16, kernel_size=3, padding=1),
            nn.ReLU(),
        )

        self.decoder = nn.Sequential(
            nn.Conv1d(in_channels=16, out_channels=32, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.Upsample(scale_factor=2, mode="nearest"),

            nn.Conv1d(in_channels=32, out_channels=16, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.Upsample(scale_factor=2, mode="nearest"),

            nn.Conv1d(in_channels=16, out_channels=1, kernel_size=3, padding=1),
        )

    def forward(self, x):
        return self.decoder(self.encoder(x))

RESULTS_DIR = ROOT / "results"
MODEL_PATH  = RESULTS_DIR / "1d_autoencoder.pt"
RESULTS_TXT = RESULTS_DIR / "1d_autoencoder_results.txt"

# Dev segments file: try RevD2 first, then data/
DEV_CSV_PRIMARY   = ROOT / "Release_Bundle_RevD2" / "I1" / "OPSSAT_nominal_dev_segments.csv"
DEV_CSV_FALLBACK  = ROOT / "data" / "OPSSAT_nominal_dev_segments.csv"

# segments.csv comes from DATA_ROOT (config.py)
sys.path.insert(0, str(ROOT))
from config import DATA_ROOT
SEGMENTS_CSV = DATA_ROOT / "segments.csv"
# ─────────────────────────────────────────────────────────────────────────────
# Locked training-only standardisation constants (Annex D6)
# ─────────────────────────────────────────────────────────────────────────────
TRAIN_MEAN = 0.129194
TRAIN_STD  = 0.285037

BATCH_SIZE = 32

# ─────────────────────────────────────────────────────────────────────────────
# Check required files
# ─────────────────────────────────────────────────────────────────────────────
missing = []
if not MODEL_PATH.exists():
    missing.append(str(MODEL_PATH))
if not RESULTS_TXT.exists():
    missing.append(str(RESULTS_TXT))
if not SEGMENTS_CSV.exists():
    missing.append(str(SEGMENTS_CSV))

if missing:
    print("ERROR: Required file(s) not found:")
    for f in missing:
        print(f"  {f}")
    sys.exit(1)

# Pick dev CSV
if DEV_CSV_PRIMARY.exists():
    DEV_CSV = DEV_CSV_PRIMARY
elif DEV_CSV_FALLBACK.exists():
    DEV_CSV = DEV_CSV_FALLBACK
else:
    print("ERROR: Required file not found:")
    print(f"  {DEV_CSV_PRIMARY}")
    print(f"  {DEV_CSV_FALLBACK}")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────────────────────
# Load threshold from results file
# ─────────────────────────────────────────────────────────────────────────────
threshold = None
for line in RESULTS_TXT.read_text().splitlines():
    if line.strip().startswith("Threshold"):
        try:
            threshold = float(line.split(":")[-1].strip())
            break
        except ValueError:
            pass

if threshold is None:
    print(f"ERROR: Could not parse threshold from {RESULTS_TXT}")
    sys.exit(1)

print(f"Locked threshold  : {threshold:.6f}  (loaded from {RESULTS_TXT.name})")

# ─────────────────────────────────────────────────────────────────────────────
# Load data
# ─────────────────────────────────────────────────────────────────────────────
print(f"Loading segments  : {SEGMENTS_CSV}")
print(f"Loading dev IDs   : {DEV_CSV}")

df  = pd.read_csv(SEGMENTS_CSV)
dev = pd.read_csv(DEV_CSV)

df["segment"]  = df["segment"].astype(str)
df["anomaly"]  = df["anomaly"].astype(int)
dev_ids        = set(dev["segment"].astype(str))


def resample_to_256(values: np.ndarray) -> np.ndarray:
    v = np.asarray(values, dtype=np.float32)
    if len(v) == 256:
        return v
    return np.interp(
        np.linspace(0.0, 1.0, 256),
        np.linspace(0.0, 1.0, len(v)),
        v,
    ).astype(np.float32)


def load_fragments(seg_ids: set) -> np.ndarray:
    arrays = []
    for sid in sorted(seg_ids):
        vals = df[df["segment"] == sid]["value"].astype(float).to_numpy()
        if len(vals) >= 2:
            arrays.append(resample_to_256(vals))
    return np.stack(arrays) if arrays else np.empty((0, 256), dtype=np.float32)


X_dev_raw = load_fragments(dev_ids)
print(f"Dev fragments     : {X_dev_raw.shape[0]}")

# ─────────────────────────────────────────────────────────────────────────────
# Apply locked standardisation
# ─────────────────────────────────────────────────────────────────────────────
X_dev_z = (X_dev_raw - TRAIN_MEAN) / TRAIN_STD
print(f"Standardisation   : mean={TRAIN_MEAN} std={TRAIN_STD}  (locked, NOT recomputed)")

# ─────────────────────────────────────────────────────────────────────────────
# Dataset / DataLoader
# ─────────────────────────────────────────────────────────────────────────────

class FragmentDataset(Dataset):
    def __init__(self, x: np.ndarray):
        self.x = torch.tensor(x[:, None, :], dtype=torch.float32)

    def __len__(self):
        return len(self.x)

    def __getitem__(self, i):
        return self.x[i]


dev_loader = DataLoader(FragmentDataset(X_dev_z), batch_size=BATCH_SIZE, shuffle=False)

# ─────────────────────────────────────────────────────────────────────────────
# Load model
# ─────────────────────────────────────────────────────────────────────────────
model = Conv1dAutoencoder()
n_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
print(f"Model params      : {n_params:,}  (expected 6,353)")

model.load_state_dict(torch.load(MODEL_PATH, map_location="cpu"))
model.eval()
print(f"Model loaded      : {MODEL_PATH}")

# ─────────────────────────────────────────────────────────────────────────────
# Inference
# ─────────────────────────────────────────────────────────────────────────────
dev_scores = []
with torch.no_grad():
    for batch in dev_loader:
        out = model(batch)
        mse = ((out - batch) ** 2).mean(dim=(1, 2))
        dev_scores.append(mse.numpy())
dev_scores = np.concatenate(dev_scores)

# ─────────────────────────────────────────────────────────────────────────────
# Dev alarm rate
# ─────────────────────────────────────────────────────────────────────────────
n_dev_total = 254  # fixed constant per task spec
n_alarms    = int((dev_scores > threshold).sum())
alarm_pct   = 100.0 * n_alarms / n_dev_total

print()
print(f"Dev alarm rate: {n_alarms}/{n_dev_total} = {alarm_pct:.2f}%")
