# config.py — set DATA_ROOT to the absolute path of your I1 data folder
# Default: Release_Bundle_RevD1/Release_Bundle_RevD1/I1 (relative to project root)
from pathlib import Path
ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT / "Release_Bundle_RevD1" / "Release_Bundle_RevD1" / "I1"
