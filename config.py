# config.py — set DATA_ROOT to the absolute path of your I1 data folder
# Default: data/ (relative to project root)
from pathlib import Path
ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT / "data"
