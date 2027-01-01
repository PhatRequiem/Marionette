"""Expose src only for direct file entry points, including the isolated browser."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
