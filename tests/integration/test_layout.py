"""Exercise public entry points and the release layout without touching the checkout."""
import ast
from shutil import copy2, copytree
import tarfile

from scripts import package
from tests.support import KitCase, MODE, ROOT, cli
import rule_audit
import upstream


class LayoutTests(KitCase):
    def test_standards_are_routed_and_shipped(self):
        index = MODE/'standards/README.md'
        shipped = set(package.sources())
        audited = set(rule_audit.files('delivery-mode'))
        pages = set(index.parent.rglob('*.md'))
        self.assertLessEqual(pages, shipped & audited)
        for page in pages - {index}:
            self.assertIn(f'({page.relative_to(index.parent)})', index.read_text())
        for language in ('java', 'python'):
            link = f'../standards/languages/{language}.md'
            for book in ('implement', 'review-code'):
                self.assertIn(link, (MODE/'playbooks'/f'{book}.md').read_text())
            for book in ('SKILL', 'playbooks/investigate'):
                self.assertNotIn(link, (MODE/f'{book}.md').read_text())

    def test_complexity_does_not_import_review(self):
        files = [ROOT/'tools/complexity.py', *(ROOT/'tools/lib/complexity').glob('*.py')]
        for path in files:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    imports = [f'{node.module}.{alias.name}' for alias in node.names]
                elif isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                else:
                    continue
                for name in imports:
                    self.assertNotRegex(name, r'^(review_scope|lib\.review)(\.|$)', str(path))

    def test_discovery_ignores_data_and_reports_invalid_modules(self):
        tests = self.project/'tests'
        tests.mkdir()
        copytree(ROOT/'tools', self.project/'tools')
        for name in ('check.py', 'support.py', '__init__.py'):
            copy2(ROOT/'tests'/name, tests/name)
        for name in ('demo', 'eval', 'fixtures'):
            (tests/name).mkdir()
            (tests/name/'__init__.py').touch()
        (tests/'demo/test_ok.py').write_text(
            'import unittest\nclass Example(unittest.TestCase):\n    def test_ok(self): pass\n')
        for name in ('eval', 'fixtures'):
            (tests/name/'test_data.py').write_text('raise AssertionError("imported data")')
            result = cli(tests/'check.py', name, fail=True)
            self.assertIn(b'unknown test suite', result.stderr)
        self.assertIn(b'Ran 1 test', cli(tests/'check.py').stderr)
        (tests/'demo/test_extra.py').write_text('raise AssertionError("must not be skipped")')
        (tests/'demo/test_extra').mkdir()
        (tests/'demo/test_extra/__init__.py').touch()
        conflict = cli(tests/'check.py', fail=True)
        self.assertIn(b'shadowed test module: tests/demo/test_extra.py', conflict.stderr)
        (tests/'demo/test_extra.py').rename(tests/'demo/extra.py')
        (tests/'demo/test_bad-name.py').touch()
        result = cli(tests/'check.py', 'demo', fail=True)
        self.assertIn(b'demo/test_bad-name.py', result.stderr)

    def test_portable_bundle(self):
        files = list(package.sources())
        self.assertEqual(len(files), len(set(files)))
        self.assertLessEqual(set((ROOT/'tools').rglob('*.py')), set(files))
        for module in (ROOT/'tests').rglob('test_*.py'):
            if module.relative_to(ROOT/'tests').parts[0] not in ('fixtures', 'eval'):
                self.assertIn(module, files)
        for path in files:
            self.assertEqual(path.resolve(), path)
            dest = self.project/path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy2(path, dest)
        for local in ('scripts/local_scratch.py', 'tests/local_scratch.py',
                      'tests/fixtures/test_local.py', 'tests/eval/test_local.py'):
            (self.project/local).write_text('# not part of the distribution')
        cli(self.project/'tools/package.py', cwd=self.base)
        with tarfile.open(self.project/'dist/deliverykit.tar.gz') as bundle:
            self.assertEqual(set(bundle.getnames()), {'deliverykit/'+str(p.relative_to(ROOT)) for p in files})
            for entry in bundle:
                self.assertTrue(entry.isfile())
                path = self.base/entry.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(bundle.extractfile(entry).read())
        unpacked = self.base/'deliverykit'
        snapshot = unpacked/'tools/upstream.py'
        self.assertEqual(cli(snapshot, 'snapshot', cwd=self.base).stdout.decode().strip(), upstream.snapshot())
        for entry in ('tools/complexity.py', 'tools/review_scope.py', 'tools/observe.py',
                      'tools/update_upstream.py', 'scripts/update_upstream.py', 'tests/check.py'):
            cli(unpacked/entry, '--help', cwd=self.base)
        cli(unpacked/'tests/check.py', 'evaluation', cwd=self.base)
        incomplete = unpacked/'tests/evaluation/incomplete'
        incomplete.mkdir()
        (incomplete/'test_example.py').write_text('# no package marker')
        missing = cli(unpacked/'tests/check.py', 'evaluation', cwd=self.base, fail=True)
        self.assertIn(b'incomplete/__init__.py', missing.stderr)
        (unpacked/'skills/delivery-mode/standards/languages/java.md').write_text('changed')
        self.assertNotEqual(cli(snapshot, 'snapshot').stdout.decode().strip(), upstream.snapshot())
