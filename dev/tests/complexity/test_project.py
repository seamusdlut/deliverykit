import os
import subprocess
import sys
import unittest
from unittest.mock import patch
from tests.complexity.support import ScannerCase, function


class ComplexityProjectTests(ScannerCase):
    def test_project_limits(self):
        self.write('src/a.py', function('a', 15, 70, 7) + function('b', 23))
        self.write('src/gen/x.py', function('skip', 21))
        self.write('other/y.py', function('other', 21))
        self.commit()
        self.cli('project', '--max-cc', '20', status=2)
        self.cli('project', '--max-cc', '20', '--max-nloc', '60', '--max-param', '8',
                 '--path', 'src', '--exclude', 'src/gen', '--write')
        self.assertEqual(self.data('--snapshot')['thresholds'], dict(CC=20, NLOC=60, PARAM=8))
        for mode in (['--snapshot'], ['--target', 'HEAD~1']):
            data = self.data(*mode, '--max-cc', '10')
            self.assertEqual({(r['name'], r['rule'], r['basis']) for r in data['items']},
                             {('a','CC','personal'), ('a','NLOC','project'), ('b','CC','project')})
            self.assertEqual(data['statistics']['python']['files'], 1)
        self.assertEqual(self.data('--snapshot', '--max-cc', '30')['thresholds']['CC'], 20)
        self.assertEqual(self.data('--snapshot', '--no-personal')['statistics']['python']['files'], 3)
        self.write('src/gen/x.py', function('skip', 35))
        self.assertFalse(self.data('--worktree')['items'])
        self.cli('configure', '--auto', 'on', '--write')
        self.cli('--worktree', '--after-edit', 'once', '--path', 'src/gen/x.py', status=2)
        self.cli('--worktree', '--path', 'other', status=2)
        self.git('clone', '-q', str(self.repo), self.root / 'second')
        self.repo = self.root / 'second'
        self.assertEqual(self.data('--snapshot')['project_limits'], {})

    def test_project_decisions(self):
        self.write('a.py', function('f', 15))
        self.cli('configure', '--max-cc', '10', '--write')
        self.cli('project', '--max-cc', '20', '--write')
        data = self.data('--worktree')
        self.assertEqual(data['items'][0]['basis'], 'personal')
        self.decide(data, '--worktree')
        self.assertEqual(self.data('--worktree')['quiet'], 1)
        self.cli('project', '--max-cc', '12', '--write')
        data = self.data('--worktree')
        self.assertEqual(data['quiet'], 0)
        self.assertEqual(data['items'][0]['basis'], 'project')
        self.cli('project', '--reset', '--write')
        self.assertEqual(self.data('--worktree')['project_limits'], {})

    def test_project_rules(self):
        self.write('A.java', 'class A { /* finally */ }')
        self.write('pmd.xml', '<ruleset><rule ref="category/java/errorprone.xml/ReturnFromFinallyBlock"/></ruleset>')
        self.commit()
        self.cli('project', '--pmd-config', 'pmd.xml', '--write')
        data = self.data('--snapshot')
        self.assertEqual(data['items'][0]['basis'], 'project')
        self.assertNotIn('EqualsNull', data['rules'])
        self.decide(data, '--snapshot')
        self.write('pmd.xml', '<!-- note -->' + (self.repo / 'pmd.xml').read_text())
        self.cli('project', '--pmd-config', 'pmd.xml', '--write')
        self.assertEqual(self.data('--worktree')['closable'], [])
        self.commit()
        self.assertEqual(self.data('--snapshot')['quiet'], 1)
        self.write('pmd.xml', '<ruleset><rule ref="https://example.invalid/foo"/></ruleset>')
        self.cli('--worktree', status=2)
        self.assertEqual(self.data('--snapshot')['quiet'], 1)
        self.cli('project', '--pmd-config', 'pmd.xml', '--write', status=2)
        self.write('pmd.xml', '<ruleset><rule ref="category/java/errorprone.xml"/></ruleset>')
        self.cli('project', '--pmd-config', 'pmd.xml', '--write')
        self.assertEqual(self.data('--worktree')['closable'], [])
        self.commit()
        self.assertEqual(self.data('--snapshot')['quiet'], 0)
        self.cli('project', '--pmd-config', '../pmd.xml', '--write', status=2)
        (self.repo / 'linked.xml').symlink_to(self.repo / 'pmd.xml')
        self.cli('project', '--pmd-config', 'linked.xml', '--write', status=2)

    @unittest.skipUnless(sys.version_info >= (3, 11), 'Ruff import uses tomllib')
    def test_ruff_import(self):
        self.write('pkg/a.py', 'print(x,y)\n')
        self.write('pyproject.toml', '[tool.ruff.lint]\nselect=["F"]\n[other]\nunsafe=true\n')
        self.cli('project', '--ruff-config', 'pyproject.toml', '--write')
        self.assertEqual(self.data('--worktree')['items'][0]['basis'], 'project')
        self.write('ruff.toml', 'extend = "../other.toml"')
        self.cli('project', '--ruff-config', 'ruff.toml', '--write', status=2)
        self.cli('project', '--ruff-config', '-', '--write')
        self.assertEqual(self.data('--worktree')['items'][0]['basis'], 'personal')

    def test_install_authorization(self):
        self.cli('install', 'ruff', status=2)
        self.assertFalse((self.root / '.deliverykit').exists())
        self.cli('configure', '--write')
        self.assertIn('复用 ruff 1.2.3', self.cli('install', 'ruff', '--write'))
        self.assertFalse((self.root / '.deliverykit/tools').exists())

    def test_tool_discovery(self):
        self.tools = []
        calls = self.count_tools()
        (self.root / 'ruff').symlink_to(self.tool)
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.defpath):
            self.assertIn('PATH 候选', self.cli('--settings', '--probe'))
        self.assertFalse(calls.exists())
        self.assertFalse((self.root / '.deliverykit.local.json').exists())

    def test_install_failure_cleanup(self):
        script = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from lib.complexity import install as installer
assert installer.reusable('2.0.0', '1.0.0', True)
assert not installer.reusable('1.0.0', '2.0.0', True)
with patch.object(installer, 'provision', side_effect=OSError('offline')):
    try:
        installer.install(['ruff', '--write'])
    except OSError as error:
        assert str(error) == 'offline'
    else:
        raise AssertionError('installation succeeded')
"""
        subprocess.run([sys.executable, '-IB', '-c', script, self.script.parent], cwd=self.repo,
                       env=dict(os.environ, HOME=str(self.root)), check=True)
        self.assertEqual(list((self.root / '.deliverykit/tools').iterdir()), [])
        self.assertFalse((self.root / '.deliverykit.local.json').exists())

    def test_exclusion_only_moves(self):
        self.cli('project', '--exclude', 'generated', '--write')
        self.write('generated/a.py', function('f', 15) + 'print(x,y)\n')
        self.commit()
        for src, dst in [('generated/a.py', 'a.py'), ('a.py', 'generated/a.py')]:
            self.git('mv', src, dst)
            work = self.data('--worktree')
            self.commit()
            self.assertEqual(work['counts'], {'review': 2})
            self.assertEqual(self.data('--target', 'HEAD~1')['items'], work['items'])

    def test_mismatched_tool_name(self):
        self.tool.write_text(self.tool.read_text().replace("print('1.2.3')", "print('ruff 1.2.3')"))
        settings = self.cli('--settings', '--probe', status=1)
        self.assertIn('ruff 1.2.3', settings)
        self.assertIn('pmd 不可用', settings)
        self.assertIn('lizard 不可用', settings)

    @unittest.skipUnless(sys.version_info >= (3, 11), 'Ruff import uses tomllib')
    def test_ruff_selection(self):
        self.write('unrelated.toml', '[other]\nversion="1"')
        self.cli('project', '--ruff-config', 'unrelated.toml', '--write', status=2)
        self.write('.ruff.toml', '[lint]\nselect=["F"]\nignore=["F821"]')
        self.cli('project', '--ruff-config', '.ruff.toml', '--write')
        data = self.data('--worktree')
        self.assertNotIn('F821', data['rules'])
        self.assertEqual(data['ruff_selection'], {'select': ['F'], 'ignore': ['F821']})
        self.assertNotIn('B006', self.cli('--settings'))

    @unittest.skipUnless(sys.version_info >= (3, 11), 'Ruff import uses tomllib')
    def test_ruff_unrelated_metadata(self):
        self.write('a.py', 'print(x,y)\n')
        for version, ignore in [('1', ''), ('2', ''), ('2', 'ignore=["F401"]')]:
            self.write('pyproject.toml', f'[project]\nversion="{version}"\n[tool.ruff.lint]\nselect=["F"]\n{ignore}')
            if version != '1':
                self.cli('--worktree', status=2)
            self.cli('project', '--ruff-config', 'pyproject.toml', '--write')
            data = self.data('--worktree')
            if version == '1':
                self.decide(data, '--worktree')
            else:
                self.assertEqual(data['quiet'], 0 if ignore else 1)
