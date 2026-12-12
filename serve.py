"""Start Research Desk from any directory: python D:\\claudeuse\\research-desk\\serve.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk.__main__ import main  # noqa: E402

main(["serve"])
