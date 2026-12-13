"""Start Research Desk from any directory: <desk folder>\\.venv\\Scripts\\python.exe <desk folder>\\serve.py

start.bat does the same and also opens a browser tab that connects by itself (python -m desk start)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk.__main__ import main  # noqa: E402

main(["serve"])
