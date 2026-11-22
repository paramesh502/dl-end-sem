"""
calibrate_and_infer.py
======================
Card I1 — Calibration verification entry point.

Loads saved .pt states (never re-trains), loads locked thresholds from results
files, runs inference on the dev set (calibration verification only), and
reports dev alarm rates.

This script has NO test scoring, NO torch.save, and cannot retrain, overwrite
a state, or score the test set.  It is the safe entry point required by the
Section 2 guardrails.

Run from project root:
    source .venv/bin/activate
    python3 scripts/calibrate_and_infer.py
"""

import sys
from pathlib import Path
import numpy as np
import pandas as pd
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from config import DATA_ROOT

# ---------------------------------------------------------------------------
# Import model definitions from their source scripts by loading only the class
# ---------------------------------------------------------------------------

# 1-D Autoencoder
class Conv1dAutoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(1, 16, kernel_size=3, padding=1), nn.ReLU(),
            nn.MaxPool1d(2),
            nn.Conv1d(16, 8, kernel_size=3, padding=1), nn.ReLU(),
            nn.MaxPool1d(2),
        )
        self.decoder = nn.Sequential(
            nn.ConvTranspose1d(8, 16, kernel_size=2, stride=2), nn.ReLU(),
            nn.ConvTranspose1d(16, 1, kernel_size=2, stride=2),
        )
    def forward(self, x):
        return self.decoder(self.encoder(x))

RESULTS = ROOT / "results"

def load_threshold_from_results(results_file: Path, keyword: str) -> float:
    """Parse threshold from a results text file by scanning for keyword."""
    for line in results_file.read_text().splitlines():
        if keyword in line and ":" in line:
            try:
                return float(line.split(":")[-1].strip().split()[0])
            except (ValueError, IndexError):
                pass
    raise ValueError(f"Could not find threshold for '{keyword}' in {results_file}")

def run_dev_inference(model_path: Path, results_file: Path, threshold_keyword: str,
                      dev_csv: Path, label: str):
    """Load model, load threshold, run on dev set, report alarm rate."""
    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")

    if not model_path.exists():
        print(f"  WARNING: {model_path} not found — skipping.")
        return

    model = Conv1dAutoencoder()
    state = torch.load(model_path, map_location="cpu")
    model.load_state_dict(state)
    model.eval()
    print(f"  Loaded state from: {model_path}")

    # Load threshold
    try:
        threshold = load_threshold_from_results(results_file, threshold_keyword)
    except (FileNotFoundError, ValueError) as e:
        print(f"  WARNING: Could not load threshold ({e}) — using 0.0")
        threshold = 0.0
    print(f"  Threshold: {threshold:.6f}")

    # Load dev data from CSV
    # OPSSAT_nominal_dev_segments.csv has columns: segment, value, ...
    dev_df = pd.read_csv(dev_csv)
    # Score each fragment individually using mean per-fragment MSE
    segments = dev_df["segment"].unique() if "segment" in dev_df.columns else None
    if segments is not None:
        scores = []
        for sid in sorted(segments):
            vals = dev_df[dev_df["segment"] == sid]["value"].astype(float).to_numpy()
            if len(vals) < 2:
                continue
            # Resample to 256
            if len(vals) != 256:
                vals = np.interp(
                    np.linspace(0.0, 1.0, 256),
                    np.linspace(0.0, 1.0, len(vals)),
                    vals,
                ).astype(np.float32)
            win = torch.tensor(vals[None, None, :], dtype=torch.float32)
            with torch.no_grad():
                recon = model(win)
            err = float(((recon - win) ** 2).mean())
            scores.append(err)
        scores = np.array(scores)
    else:
        # Fallback: treat CSV rows as a flat series, score in windows of 256
        series = dev_df.iloc[:, 0].astype(np.float32).to_numpy()
        WINDOW = 256
        scores = []
        for i in range(0, len(series) - WINDOW + 1, WINDOW):
            win = torch.tensor(series[i:i+WINDOW][None, None, :], dtype=torch.float32)
            with torch.no_grad():
                recon = model(win)
            err = float(((recon - win) ** 2).mean())
            scores.append(err)
        scores = np.array(scores)

    if len(scores) == 0:
        print("  WARNING: No dev windows to score.")
        return

    alarms = int((scores >= threshold).sum())
    alarm_rate = alarms / len(scores)
    print(f"  Dev windows scored : {len(scores)}")
    print(f"  Dev alarm count    : {alarms}")
    print(f"  Dev alarm rate     : {100*alarm_rate:.2f}%")
    print(f"  (No test scoring — calibration verification only)")


if __name__ == "__main__":
    DATA = DATA_ROOT
    DEV_CSV = DATA / "OPSSAT_nominal_dev_segments.csv"

    # OPSSAT 1-D autoencoder on dev set
    # (Dev set is the OPSSAT-AD development partition; no test labels used)
    run_dev_inference(
        model_path=RESULTS / "1d_autoencoder.pt",
        results_file=RESULTS / "1d_autoencoder_results.txt",
        threshold_keyword="Threshold",
        dev_csv=DEV_CSV,
        label="OPSSAT-AD 1-D Autoencoder — dev inference",
    )

    print("\nDone. No test sets were scored. No model states were saved.")
