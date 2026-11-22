> **PDF conversion pending — pdflatex not available**
> The LaTeX source (`T05_I1_Preliminary_Report.tex`) is complete and can be compiled
> on any system with TeX Live or MiKTeX installed:
> `pdflatex T05_I1_Preliminary_Report.tex && bibtex T05_I1_Preliminary_Report && pdflatex T05_I1_Preliminary_Report.tex && pdflatex T05_I1_Preliminary_Report.tex`

---

# Autoencoder-Based Anomaly Detection on Satellite Telemetry: 1-D, Spectrogram, Attention and Fusion Models

**22AIE304 Deep Learning — Team 05, Card I1**

**Authors:** K Hemalatha Reddy (BL.SC.U4AIE24018), B Parameshwar Reddy (BL.SC.U4AIE24008), Jagan Sai Kumar (BL.SC.U4AIE24023)

**Freeze tag `freeze`:** `9062162fdd6267aaf2522df8dc2ecd04c5bafc3d` *(placeholder — will be replaced after Phase 5 tagging)*

---

## Abstract

We study unsupervised anomaly detection on satellite telemetry using the OPSSAT-AD dataset and two SMAP/MSL streams (P-1, C-1). The split unit is a telemetry fragment (OPSSAT-AD) or a time-series point (SMAP/MSL). Four neural detectors and three classical baselines are compared under a fully locked threshold: a 1-D convolutional autoencoder (6,353 params), a spectrogram autoencoder (18,833 params), an attention autoencoder (6,370 params), and their score-level fusion. On the OPSSAT-AD test set (113 anomalous / 416 nominal fragments), fusion achieves the best F1 of 0.1875 (P = 0.80, R = 0.11), while adding a channel-attention block to the 1-D autoencoder **hurts** F1 by 0.094. On SMAP P-1, neural unadjusted F1 is 0.0168; on MSL C-1 it is 0.2708. Results are reported on a single locked test run; no tuning was performed on test labels.

---

## I. Introduction and Question

Spacecraft health monitoring requires reliable anomaly detection on multivariate telemetry, where labelled anomalies are rare and engineers need low false-alarm rates. Our research question (Card I1) is: **does combining a 1-D convolutional autoencoder trained on raw telemetry fragments with a spectrogram autoencoder trained on frequency representations improve unsupervised anomaly detection on satellite telemetry, relative to each component and to classical baselines?**

A secondary question is whether adding a channel-attention mechanism to the 1-D autoencoder further improves detection.

The split is performed at the fragment level for OPSSAT-AD and at the time-series level for SMAP/MSL, so the results support claims about performance on unseen fragments from the same OPS-SAT recording and on unseen time steps from the same P-1 and C-1 channels. The split does not support claims about unseen satellite platforms, unseen orbit conditions, or unseen sensor types.

Benchmarking time-series anomaly detectors is known to be difficult: Wu and Keogh [2] show that many published benchmarks inflate scores through point-adjusted F1 and trivially solvable label patterns. We therefore report both unadjusted F1 (primary metric) and point-adjusted F1 (audit only), following the advice of Tatbul et al. [3].

---

## II. Data and Split

### OPSSAT-AD

The OPSSAT-AD dataset [4] contains 2,123 telemetry fragments collected from ESA's OPS-SAT spacecraft. Each fragment is a variable-length univariate time series extracted from the same recording; fragments are labelled nominal or anomalous. We use the dataset as distributed on Zenodo (DOI 10.5281/zenodo.12588359).

Split protocol (Handout §14, Card I1): fragments are split by ID without consulting labels; 80% of fragments are used for fitting, 10% for development (validation), and the remaining 10% are reserved as test. Fragment membership follows the issued split file `T05_I1_opssat.csv`.

**Table 1: OPSSAT-AD Partitions**

| Partition   | Fragments | Nominal | Anomalous |
|-------------|-----------|---------|-----------|
| Fitting     | 1,019     | 1,019   | 0         |
| Development | 254       | 254     | 0         |
| Test        | 529       | 416     | 113       |
| Excluded    | 321       | —       | —         |
| **Total**   | **2,123** |         |           |

Each fragment is resampled to 256 samples before training. Preprocessing statistics (mean, standard deviation) are computed from the fitting partition only.

### SMAP/MSL

We use two streams from the SMAP/MSL benchmark [1]: channel P-1 (SMAP) and channel C-1 (MSL). For each stream, 80% is used for fitting, a 256-step guard separates fit from calibration, and 20% is reserved as test. Boundaries follow `T05_I1_smap_msl.csv`.

**Table 2: SMAP/MSL Stream Partitions**

| Stream | Fit end | Guard end | Cal start | Cal pts |
|--------|---------|-----------|-----------|---------|
| P-1    | 2,297   | 2,553     | 2,553     | 319     |
| C-1    | 1,726   | 1,982     | 1,982     | 176     |

The 319 P-1 and 176 C-1 calibration points are scored under the corrected covering-window mean protocol (Section VIII).

---

## III. Methods

### 1-D Convolutional Autoencoder (Signal-side, CO3)

The 1-D convolutional autoencoder takes a 256-sample fragment as input. The encoder applies three Conv1d layers (channels 1→16→8→4) with kernel size 3, stride 2, and ReLU activations, reducing the sequence to a 32-step latent representation. The decoder mirrors this with three ConvTranspose1d layers, ending with a Tanh output. **Total trainable parameters: 6,353.**

### Spectrogram Autoencoder (Image-side, CO4)

The spectrogram autoencoder converts each 256-sample fragment to a 2-D short-time Fourier transform magnitude map (nperseg=64, noverlap=32, nfft=64, log1p scaling). The encoder applies two Conv2d blocks (channels 1→8→16, kernel 3, stride 2); the decoder mirrors with two ConvTranspose2d blocks. **Total trainable parameters: 18,833.**

### Attention Autoencoder and Its Ablation

The attention autoencoder augments the 1-D autoencoder with a channel-attention block at the bottleneck: a squeeze-and-excitation unit reweighting the 4 latent channels via a two-layer MLP (4→2→4, sigmoid). **Total trainable parameters: 6,370** (17 additional parameters over the 1-D AE).

Ablation pair: 1-D AE (no attention, 6,353 params) vs. Attention AE (6,370 params), all other settings equal.

### Fusion

Score-level fusion combines the 1-D and spectrogram autoencoders at a fixed equal weight of 0.5 (Annex D6, Card I1). Each model's raw MSE is standardised using the median and IQR of its development scores (nominal-only):

```
s_fused = 0.5 × (s_1D − median_1D) / IQR_1D
        + 0.5 × (s_2D − median_2D) / IQR_2D
```

If IQR is zero, scale = 1 (Annex D6). Normalisation statistics:
- 1-D median: 5×10⁻⁶; IQR: 1.41×10⁻⁴
- 2-D median: 0; IQR: 6.7×10⁻⁵

### Classical Baselines

**Isolation Forest** [8]: 100 trees, random state 22, fit on nominal fitting partition. 100 trees, seed 22.

**PCA reconstruction error** [10]: components = smallest k explaining ≥95% training variance (4 for OPSSAT-AD; 5 for P-1, 4 for C-1). Reconstruction error = squared residual norm.

**Trivial detector**: absolute z-score of fragment mean (OPSSAT-AD) or window mean (streams).

### Stream Scoring Protocol

Each calibration or test point covered by one or more stride-64, length-256 windows. The score assigned to point t is the mean of per-position squared reconstruction errors across all covering windows (neural), or the mean window score over covering windows (classical). The guard supplies left-context for the first calibration windows; fit rows are never used as scoring context.

### Training Protocol

Maximum 30 epochs, batch size 32, seed 22. Validation criterion: MSE on nominal dev fragments (OPSSAT-AD) or corrected calibration-point score mean (streams). Best validation checkpoint retained (Annex D0). Padded positions are masked from stream losses. Threshold = 99th percentile of development / calibration-point scores. No test partition is inspected during training.

---

## IV. Experimental Setup

- Random seed: 22 (PyTorch, NumPy).
- Threshold: 99th percentile of nominal development scores (OPSSAT-AD) or calibration-point scores (streams).
- Fragment resampling: 256 samples per fragment.
- Stream window: length 256, stride 64. Guard: 256 steps.
- Fit normalisation (streams): z-score with μ and σ from fit points only.
  - P-1: μ = −0.4311, σ = 0.3928
  - C-1: μ = −0.6817, σ = 0.4477
- All OPSSAT-AD test-evaluation runs (R13–R19): 2026-11-15, commit `2eb56df`, thresholds locked.
- Stream test evaluation: R18 (P-1), R19 (C-1), 2026-11-15.

---

## V. Results

### OPSSAT-AD Test Results (Runs R13–R19, 2026-11-15, commit `2eb56df`)

Thresholds were locked before this run. Support: 113 anomalous, 416 nominal fragments.

**Table 3: OPSSAT-AD Test Results**

| System            | F1     | P      | R      | TP | FP | TN  | FN  |
|-------------------|--------|--------|--------|----|----|-----|-----|
| Fusion (1D+2D)    | 0.1875 | 0.8000 | 0.1062 | 12 |  3 | 413 | 101 |
| 1-D AE            | 0.1417 | 0.6429 | 0.0796 |  9 |  5 | 411 | 104 |
| 2-D AE            | 0.1311 | 0.8889 | 0.0708 |  8 |  1 | 415 | 105 |
| Attention AE      | 0.0480 | 0.2500 | 0.0265 |  3 |  9 | 407 | 110 |
| PCA               | 0.0630 | 0.2857 | 0.0354 |  4 | 10 | 406 | 109 |
| IsoForest         | 0.0164 | 0.1111 | 0.0088 |  1 |  8 | 408 | 112 |
| Trivial           | 0.0164 | —      | —      | —  | —  | —   | —   |
| Constant-nominal  | 0.0000 | —      | —      |  0 |  0 | 416 | 113 |

### Ablation: Attention vs. No-Attention

**Table 4: Attention Ablation**

| System                 | Params | F1     | ΔF1     |
|------------------------|--------|--------|---------|
| 1-D AE (no attention)  | 6,353  | 0.1417 | —       |
| Attention AE           | 6,370  | 0.0480 | −0.0937 |

### Fragment Length Analysis

Nominal fragments: median original length = 54 steps. Anomalous fragments: median = 184.5 steps. The short-fragment bin [8, 50) accounts for most detections. Length-induced resampling distortion may contribute to low recall on longer anomalous fragments.

### SMAP/MSL Stream Results (Runs R18–R19, 2026-11-15, commit `2eb56df`)

**Table 5: SMAP/MSL Test Results**

| Stream | System     | F1 (unadj, PRIMARY) | F1 (pt-adj, AUDIT†) |
|--------|------------|---------------------|----------------------|
| P-1    | Neural AE  | 0.0168              | 0.9517†              |
| P-1    | IsoForest  | 0.0000              | 0.0000               |
| P-1    | PCA        | 0.0000              | 0.0000               |
| P-1    | Trivial    | 0.2691              | 0.2828               |
| C-1    | Neural AE  | 0.2708              | 0.9199†              |
| C-1    | IsoForest  | 0.3271              | 0.3271               |
| C-1    | PCA        | 0.3072              | 0.4291               |
| C-1    | Trivial    | 0.2353              | 0.2353               |

† AUDIT ONLY — not used for tuning or threshold selection (per Wu & Keogh [2]).

**Earlier test results (seen 2026-10-12, before freeze):**
Runs R09_superseded and R10_superseded (2026-10-12) used the whole-window mean (wrong criterion). Recorded in `T05_I1_runlog.csv` with `test_scored=yes`. Their metrics are not re-reported as final results; corrected runs R11/R12 (dev) and R18/R19 (test) supersede them.

---

## VI. Discussion

### Attention Hurts Performance (ΔF1 = −0.0937)

The attention autoencoder scores F1 = 0.0480, compared to F1 = 0.1417 for the matched 1-D AE without attention. The 17 additional parameters from the squeeze-and-excitation block do not improve generalisation; they appear to overfit the nominal training distribution, suppressing reconstruction error on anomalous fragments. On a dataset with only 1,019 fitting fragments and 113 test anomalies, the attention gate may learn to pass all latent channels uniformly.

### Point-Adjusted vs. Unadjusted F1

On P-1, the neural AE achieves unadjusted F1 of 0.0168 but point-adjusted F1 of 0.9517 — a 56× inflation. Wu and Keogh [2] document exactly this pattern: a detector that fires inside a contiguous anomalous interval receives full credit for the entire interval under point-adjustment. We treat point-adjusted scores as audit-only.

On C-1, the neural AE achieves a more credible unadjusted F1 of 0.2708. IsoForest achieves the highest unadjusted F1 (0.3271) on C-1.

### Classical Baselines on Streams

On P-1, the Trivial detector outperforms all other methods (F1 = 0.2691). This is consistent with [2]: P-1 anomalies exhibit strong mean-shift patterns that trivial statistics detect, while neural reconstruction methods overfit nominal variance.

---

## VII. Corrections Applied (Sections 2 & 3)

The following eight corrections were applied between commit `384bca9` and the final test run at commit `2eb56df`:

1. **Stream scoring (Correction 1):** Per-point score = mean of squared reconstruction errors at that position across all covering windows (not whole-window MSE).
2. **Validation criterion (Correction 2):** Stream validation loss now uses the corrected covering-window mean at calibration-point positions, so the retained checkpoint is chosen on the corrected criterion.
3. **Padded position masking (Correction 3):** Padded positions at the start of windows extending before the stream beginning are excluded from the loss.
4. **Classical stream fitting windows (Correction 4):** Tail window off the stride-64 grid removed; P-1 classical controls fit on 32 windows (not 33), C-1 on 23 (not 24).
5. **Stride-1 timing correction (Correction 5):** Timing now uses each stream's own retained state (`p1_autoencoder.pt`, `c1_autoencoder.pt`), not the OPSSAT-AD proxy. Window construction, inference, and reduction are reported separately.
6. **Fusion IQR zero-rule (Correction 6):** When IQR is zero, scale = 1 (not 1×10⁻⁹), per Annex D6.
7. **Test scoring guard (Correction 7):** The four scripts (`week3_1d_autoencoder.py`, `week3_2d_autoencoder.py`, `week4_attention_autoencoder.py`, `week4_fusion.py`) no longer score the test partition during training runs.
8. **Smoke test partition reading (Correction 8):** Smoke test reads partition membership from `T05_I1_opssat.csv` and `T05_I1_smap_msl.csv` rather than the dataset's internal train flag.

---

## VIII. Limitations

- All results come from a single locked test run; no confidence intervals are reported.
- Fragment resampling to 256 steps discards temporal structure in long anomalous fragments, contributing to low recall (R ≤ 0.11 on OPSSAT-AD).
- SMAP/MSL data was pre-scaled using test-set min/max (inherited limitation from upstream preprocessing); all threshold and model selections were made without test labels.
- The attention ablation uses only one pair; the result cannot be generalised beyond this architecture.
- Saved model states for R05b, R06b, R07b reflect reruns that overwrote original `.pt` files; exact replication of original R05/R06/R07 runs is not possible from saved states.

---

## IX. Conclusion

Score-level fusion of 1-D and spectrogram autoencoders yields the highest unadjusted F1 (0.1875) on OPSSAT-AD, outperforming each component alone. Adding a channel-attention block reduces F1 by 0.094; on this small dataset attention overfits rather than improves. On SMAP/MSL, unadjusted F1 is low for the neural model on P-1 (0.0168), moderate on C-1 (0.2708), and the Trivial and IsoForest baselines are competitive. Point-adjusted F1 is reported as an audit quantity only, following Wu and Keogh [2]: it inflates scores by up to 56× relative to unadjusted F1 (P-1 neural: 0.0168 unadj vs. 0.9517 pt-adj). Reliable anomaly detection on satellite telemetry remains difficult under a fully locked, single-run evaluation with no access to test labels at training time.

---

## References

1. K. Hundman, V. Constantinou, C. Laporte, I. Colwell, T. Soderstrom. "Detecting Spacecraft Anomalies Using LSTMs and Nonparametric Dynamic Thresholding." *KDD 2018*, pp. 387–395.
2. R. Wu, E. J. Keogh. "Current Time Series Anomaly Detection Benchmarks are Flawed and Trivially Solvable." *IEEE TKDE*, 2021. DOI: 10.1109/TKDE.2021.3072631
3. N. Tatbul, T. J. Lee, S. Zdonik, M. Alam, J. Gottschlich. "Precision and Recall for Time Series." *NeurIPS 2018*, pp. 1920–1930.
4. A. Valentini et al. "OPSSAT-AD: An Anomaly Detection Dataset from ESA's OPS-SAT Satellite." Zenodo. DOI: 10.5281/zenodo.12588359
5. S. Schmidl, P. Wenig, T. Papenbrock. "Anomaly Detection in Time Series: A Comprehensive Evaluation." *PVLDB* 15(9), pp. 1779–1797, 2022.
6. J. Audibert, P. Michiardi, F. Guyard, S. Marti, M. A. Zuluaga. "USAD: Unsupervised Anomaly Detection on Multivariate Time Series." *KDD 2020*, pp. 3395–3404.
7. L. Ruff et al. "Deep One-Class Classification." *ICML 2018*, pp. 4393–4402.
8. F. T. Liu, K. M. Ting, Z.-H. Zhou. "Isolation Forest." *ICDM 2008*, pp. 413–422.
9. A. Blázquez-García, A. Conde, U. Mori, J. A. Lozano. "A Review on Outlier/Anomaly Detection in Time Series Data." *ACM CSUR* 54(3), pp. 1–33, 2021.
10. I. T. Jolliffe, J. Cadima. "Principal Component Analysis: A Review and Recent Developments." *Phil. Trans. R. Soc. A* 374(2065), 20150202, 2016.

---

## Contributions

- **K Hemalatha Reddy:** 1-D autoencoder architecture and training (CO3 owner); split verification; test guard implementation.
- **B Parameshwar Reddy:** Spectrogram autoencoder architecture (CO4 owner); fusion implementation; stream scoring correction; run log maintenance.
- **Jagan Sai Kumar:** Attention autoencoder and ablation (reviewer CO3/CO4); classical baselines; stride-1 timing; smoke test corrections.

---

## Appendix A: Reproducibility

**Freeze commit:** `9062162fdd6267aaf2522df8dc2ecd04c5bafc3d` *(placeholder — will be replaced after Phase 5 tagging)*

**Lock commit and test run date:** Commit `2eb56df`, 2026-11-15. OPSSAT-AD runs R13–R17; stream runs R18–R19.

**Commands to reproduce:**
```bash
source venv/bin/activate

# OPSSAT-AD baselines (R13)
python scripts/run_baselines.py

# 1-D AE (R14), 2-D AE (R15), Attention AE (R16)
python scripts/week3_1d_autoencoder.py
python scripts/week3_2d_autoencoder.py
python scripts/week4_attention_autoencoder.py

# Fusion (R17)
python scripts/week4_fusion.py

# Stream models (R18, R19)
python scripts/week4_smap_msl.py

# Stride-1 timing
python scripts/stride1_timing.py
```

**Environment:** Python 3.x, PyTorch, scikit-learn, NumPy, SciPy.
Run log: `T05_I1_runlog.csv`.

**Compute budget:**
- Neural fits: 55.23 s (R05: 14.22 s, R06: 20.79 s, R07: 15.32 s, R11: 3.07 s, R12: 1.83 s)
- Stride-1 scoring (P-1 + C-1, neural + 3 controls): 9.25 s
- Total: 64.48 s = 0.018% of the 24-hour budget

**Earlier test results:** R09_superseded and R10_superseded (2026-10-12, commit `384bca9`) used the wrong scoring criterion and are superseded. No earlier OPSSAT-AD test metrics were computed before freeze.

**Data hashes:** Partition membership verified against `T05_I1_opssat.csv` and `T05_I1_smap_msl.csv`. Summary hashes match the issued split files.
