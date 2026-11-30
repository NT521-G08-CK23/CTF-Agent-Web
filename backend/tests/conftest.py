import sys
from pathlib import Path

# repository root: makes `backend.app` and `dataset_evaluation` importable
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
