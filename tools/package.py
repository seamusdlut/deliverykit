"""Compatibility entry point for scripts/package.py."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.package import main, sources

if __name__ == '__main__':
    main()
