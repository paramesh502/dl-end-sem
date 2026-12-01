# Data Directory

This directory holds dataset files required for reproduction.

## Files

- `OPSSAT_nominal_dev_segments.csv` — issued OPSSAT-AD dev split (from Release_Bundle_RevD2/I1/)
- `labeled_anomalies.csv` — SMAP/MSL stream anomaly labels (from Release_Bundle_RevD2/I1/)
- `segments.csv` — OPSSAT-AD telemetry fragments (download from Zenodo DOI 10.5281/zenodo.12588359)

## Obtaining the data

The OPSSAT-AD dataset is available at:
  https://zenodo.org/record/12588359
  DOI: 10.5281/zenodo.12588359 (accessed 2026-09-30)
  Licence: CC BY 4.0
  Transferred bytes: 30,379,311 B

Download `segments.csv` and place it in this directory before running any scripts.
The split files (`OPSSAT_nominal_dev_segments.csv`, `labeled_anomalies.csv`) are
provided in this directory and committed to the repository.
