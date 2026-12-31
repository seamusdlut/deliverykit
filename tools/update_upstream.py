"""Compatibility entry point for scripts/update_upstream.py."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.update_upstream import check, run

__all__ = ['check', 'run']

if __name__ == '__main__':
    run()
