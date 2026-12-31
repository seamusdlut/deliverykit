"""Run offline checks from the development tree."""
import argparse
from pathlib import Path
import sys
import unittest

DEV = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DEV.parent/'tools'), str(DEV)]

from tests import support
TEST_DATA_DIRS = ('fixtures', 'eval')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', type=Path, default=support.LOCK)
    parser.add_argument('suite', nargs='?', help='test directory, e.g. review or complexity')
    args = parser.parse_args()
    support.LOCK = args.lock.resolve()
    start = DEV/'tests'
    if args.suite:
        if (args.suite in TEST_DATA_DIRS or not args.suite.isidentifier()
                or not (start/args.suite/'__init__.py').is_file()):
            parser.error('unknown test suite')
        start /= args.suite
    # Load exactly the validated modules, without rediscovering data packages.
    modules = []
    for case in sorted(start.rglob('test_*.py')):
        if case.relative_to(DEV/'tests').parts[0] in TEST_DATA_DIRS:
            continue
        parts = case.relative_to(DEV).with_suffix('').parts
        if not all(part.isidentifier() for part in parts):
            parser.error(f'invalid test module: {case.relative_to(DEV)}')
        if (case.with_suffix('')/'__init__.py').is_file():
            parser.error(f'shadowed test module: {case.relative_to(DEV)}')
        for folder in case.parents:
            if folder == DEV:
                break
            if not (folder/'__init__.py').is_file():
                parser.error(f'missing test package marker: {folder.relative_to(DEV)}/__init__.py')
        modules.append('.'.join(parts))
    suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
    if not suite.countTestCases():
        parser.error('no tests found')
    return not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == '__main__':
    sys.exit(main())
