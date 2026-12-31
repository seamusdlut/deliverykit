"""Exercise public entry points and the release layout without touching the checkout."""
import ast
import json
import os
import subprocess
import sys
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
        tests = self.project/'dev/tests'
        tests.mkdir(parents=True)
        copytree(ROOT/'tools', self.project/'tools')
        for name in ('check.py', 'support.py', '__init__.py'):
            copy2(ROOT/'dev/tests'/name, tests/name)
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

        incomplete = tests/'demo/incomplete'
        incomplete.mkdir()
        (incomplete/'test_example.py').write_text('# no package marker')
        missing = cli(tests/'check.py', 'demo', fail=True)
        self.assertIn(b'incomplete/__init__.py', missing.stderr)

    def test_portable_bundle(self):
        files = list(package.sources())
        self.assertEqual(len(files), len(set(files)))
        self.assertLessEqual(set((ROOT/'tools').rglob('*.py')), set(files))
        for path in files:
            self.assertEqual(path.resolve(), path)
            dest = self.project/path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy2(path, dest)
        copytree(ROOT/'dev/scripts', self.project/'dev/scripts')
        for local in ('dev/scripts/local.py', '.deliverykit.local.json', 'dev/private.md'):
            (self.project/local).write_text('must not ship')
        cli(self.project/'dev/scripts/package.py', cwd=self.base)
        with tarfile.open(self.project/'dev/dist/deliverykit.tar.gz') as bundle:
            self.assertEqual(set(bundle.getnames()), {'deliverykit/'+str(p.relative_to(ROOT)) for p in files})
            for entry in bundle:
                self.assertTrue(entry.isfile())
                self.assertIn(entry.name.split('/')[1], {
                    'tools', 'skills', 'adapters', 'docs', 'upstream.lock', 'README.md',
                    'deliverykit.example.json', 'Install-DeliveryKit.command', 'Install-Pstack-Entries.command'})
                path = self.base/entry.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(bundle.extractfile(entry).read())
        kit = self.base/'deliverykit'
        snapshot = kit/'tools/upstream.py'
        self.assertEqual(cli(snapshot, 'snapshot', cwd=self.base).stdout.decode().strip(), upstream.snapshot())
        for entry in ('complexity', 'review_scope', 'observe', 'update_upstream'):
            cli(kit/'tools'/f'{entry}.py', '--help', cwd=self.base)
        self.assertTrue(json.loads(cli(kit/'tools/evaluate.py', 'list').stdout)['cases'])
        self.assertFalse(json.loads(cli(kit/'tools/rule_audit.py').stdout)['broken_links'])
        for host in ('shared', 'qoder'):
            with self.subTest(host=host):
                self.check_upgrade(kit, host)

    def check_upgrade(self, kit, host):
        home = self.base/host
        home.mkdir()
        config = kit/'.deliverykit.local.json'
        settings = json.dumps({'timezone': 'UTC', 'upstreams': {
            repo: str(upstream.env.locate(repo)) for repo in upstream.REPOS}})
        config.write_text(settings)

        hosts = ['--host', host] if host == 'qoder' else []

        def bootstrap(action, expected=0):
            result = subprocess.run([sys.executable, '-IB', kit/'tools/bootstrap.py', action, '--offline', *hosts],
                                    cwd=self.base, env=dict(os.environ, HOME=str(home)), capture_output=True)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return result

        # Install a previous revision, then replace the changed product file in place.
        rule = kit/'skills/delivery-mode/standards/languages/java.md'
        original = rule.read_bytes()
        rule.write_bytes(original + b'\nPrevious revision\n')
        bootstrap('bootstrap')
        entry = home/upstream.env.HOSTS[host]/'delivery-mode'
        self.assertEqual(entry.readlink(), kit/'skills/delivery-mode')
        record = kit/'.deliverykit/activation.json'
        before = record.read_bytes()
        rule.write_bytes(original)
        bootstrap('sync')
        self.assertNotEqual(before, record.read_bytes())
        self.assertEqual(json.loads(record.read_text())[str(entry)]['snapshot'], upstream.snapshot())
        current = record.read_bytes()
        bootstrap('sync')
        self.assertEqual(record.read_bytes(), current)
        bootstrap('doctor')
        bootstrap('check')
        self.assertEqual(config.read_text(), settings)
        self.assertFalse((kit/'dev').exists())
        # A broken release must fail before it can replace the activation record.
        prompts = kit/'tools/resources/eval/prompts.json'
        valid = prompts.read_bytes()
        prompts.write_text('{}')
        failure = bootstrap('sync', expected=1)
        self.assertIn(b'case keys differ', failure.stderr)
        self.assertEqual(record.read_bytes(), current)
        prompts.write_bytes(valid)
        bootstrap('uninstall')
        self.assertFalse(entry.is_symlink())
