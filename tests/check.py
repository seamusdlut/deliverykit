"""Run offline checks from a checkout or an extracted source bundle."""
import argparse
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT)]

from tests import support


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', type=Path, default=support.LOCK)
    parser.add_argument('suite', nargs='?', help='test directory, e.g. review or complexity')
    args = parser.parse_args()
    support.LOCK = args.lock.resolve()
    start = ROOT/'tests'
    if args.suite:
        if not args.suite.isidentifier() or not (start/args.suite/'__init__.py').is_file():
            parser.error('unknown test suite')
        start /= args.suite
    # unittest silently skips a directory without its package marker.
    for case in start.rglob('test_*.py'):
        if case.is_relative_to(ROOT/'tests/fixtures'):
            continue
        for folder in case.parents:
            if folder == ROOT:
                break
            if not (folder/'__init__.py').is_file():
                parser.error(f'missing test package marker: {folder.relative_to(ROOT)}/__init__.py')
    suite = unittest.defaultTestLoader.discover(str(start), pattern='test_*.py', top_level_dir=str(ROOT))
    if not suite.countTestCases():
        parser.error('no tests found')
    return not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == '__main__':
    sys.exit(main())
