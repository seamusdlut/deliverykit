import os
import subprocess
import sys
from unittest.mock import patch
from tests.complexity.support import ScannerCase, function


class ComplexityEditTests(ScannerCase):
    def test_after_edit(self):
        calls = self.count_tools()
        self.write('x.py', function('f', 19)+'print(defined)\n')
        self.write('Y.java', 'int foo() {} // #17,1,0\n')
        self.write('other.py', function('other', 40))
        self.cli('configure', '--max-cc', '15', '--write')
        self.assertIn('15 本机', self.cli('--settings'))
        args = ['--worktree', '--path', 'x.py', '--path', 'Y.java', '--after-edit']
        self.assertIn('未扫描', self.cli(*args, 'auto'))
        self.assertFalse(calls.exists())
        self.assertIn('未扫描', self.cli(*args, 'once'))
        self.assertFalse(calls.exists())
        self.cli('configure', '--auto', 'on', '--write')
        data = self.data(*args, 'once')
        self.assertEqual(set(data['versions']), {'pmd', 'lizard', 'ruff'})
        self.assertEqual(data['thresholds']['CC'], 15)
        self.assertEqual({r['path'] for r in data['items']}, {'x.py', 'Y.java'})
        self.assertEqual({r['kind'] for r in data['items']}, {'review'})
        before = calls.read_bytes()
        self.cli('configure', '--auto', 'off', '--write')
        self.assertIn('未扫描', self.cli(*args, 'auto'))
        self.assertEqual(before, calls.read_bytes())
        self.assertIn('print(defined)', (self.repo/'x.py').read_text())
        self.cli('configure', '--auto', 'on', '--write')
        self.assertIn('ruff 1.2.3', self.cli('--settings', '--probe'))
        self.write('x.py', function('f', 19)+'defined = 1\nprint(defined)\n')
        self.write('z.py', function('z', 22))
        fixed = self.data(*args, 'auto', '--path', 'z.py')
        self.assertNotIn('F821', str(fixed['items']))
        self.assertEqual(fixed['statistics']['python']['files'], 2)
        self.write('.gitignore', 'z.py\n')
        self.assertIn('被忽略', self.cli(*args, 'auto', '--path', 'z.py', status=1))
        self.cli(*args, 'once', '--path', '.', status=2)
        self.cli('--worktree', '--after-edit', 'auto', status=2)

    def test_dirty_start(self):
        self.cli('configure', '--auto', 'on', '--write')
        self.write('x.py', function('f', 15))
        self.commit()
        self.write('x.py', function('f', 8))
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from complexity import options, report, render
from lib.complexity.edit import capture
from pathlib import Path
args = options(sys.argv[2:])
start = capture(args)
for cc in (12, 15):
    Path('x.py').write_text('def f(): return 1 #%d,1,0\\n' % cc)
    work = report(args)[0]
    edit = report(args, start)[0]
    print(render(args, edit))
    if cc == 15:
        assert work['empty']
    else:
        assert work['items'][0]['before'] == 15
print(render(args, report(args, {})[0]))
"""
        result = subprocess.check_output(
            [sys.executable, '-IB', '-c', code, self.script.parent, *self.tools, '--worktree',
             '--path', 'x.py', '--after-edit', 'once'], cwd=self.repo, text=True,
            env=dict(os.environ, HOME=str(self.root)))
        for value in ('8→12', '8→15', '本次归因未核实'):
            self.assertIn(value, result)

    def test_personal_git_ignores(self):
        self.cli('configure', '--auto', 'on', '--write')
        calls = self.count_tools()
        self.write('private.py', function('internal', 17))
        self.write('kept.py', function('public', 11))
        self.commit()
        self.git('rm', '--cached', 'private.py')
        self.write('private.py', function('internal', 20))
        self.write('new.py', function('new', 19))
        self.write('kept.py', function('public', 12))
        config = self.root / 'xdg'
        (config / 'git').mkdir(parents=True)
        (config / 'git/ignore').write_text('*.py\n')
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(config)):
            scan = ['--worktree', '--after-edit', 'once', '--path', 'private.py', '--path', 'new.py']
            data = self.data(*scan, status=1)
            self.assertEqual(data['counts'], {'gap': 2})
            self.assertFalse(calls.exists())
            data = self.data('--worktree', status=1)
            self.assertEqual([f['path'] for f in data['functions']], ['kept.py'])
            (self.root / '.gitconfig').write_text('[core]\nexcludesFile = ~/personal\n')
            (self.root / 'personal').write_text('new.py\n')
            self.assertEqual(self.data(*scan, status=1)['functions'][0]['path'], 'private.py')
            self.git('config', 'core.excludesFile', str(config / 'git/ignore'))
            self.assertEqual(self.data(*scan, status=1)['counts'], {'gap': 2})

    def test_move_with_one_surviving_path(self):
        self.write('a.py', 'print(defined)\n')
        self.write('b.py', 'pass\n')
        self.commit()
        (self.repo / 'a.py').unlink()
        self.write('b.py', 'pass\nprint(defined)\n')
        self.assertEqual(self.data('--worktree')['counts'], {'review': 2})
        self.commit()
        self.write('b.py', 'pass\n')
        self.write('c.py', 'print(defined)\n')
        self.assertEqual(self.data('--worktree')['counts'], {'review': 2})

    def test_after_edit_decision(self):
        self.cli('configure', '--auto', 'on', '--write')
        self.write('f.py', function('f', 18))
        scan = ['--worktree', '--after-edit', 'once', '--path', 'f.py']
        self.decide(self.data(*scan), *scan)
        self.assertEqual(self.data(*scan)['quiet'], 1)

    def test_after_edit_opt_in(self):
        calls = self.count_tools()
        self.write('a.py', function('f', 18))
        scan = ['--worktree', '--after-edit', 'auto', '--path', 'a.py']
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        self.cli('project', '--max-cc', '14', '--write')
        with patch.dict(os.environ, GIT_DIR='invalid'):
            self.assertEqual(self.data(*scan), {'skipped': 'disabled'})
        self.assertFalse(calls.exists())
        self.cli('project', '--auto', 'on', '--write')
        other = self.root / 'other'
        self.git('clone', '-q', str(self.repo), other)
        original, self.repo = self.repo, other
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        self.repo = original
        self.assertEqual(self.cli('auto-status').strip(), 'on')
        self.assertTrue(self.data(*scan)['items'])
        self.cli('configure', '--auto', 'on', '--write')
        self.cli('project', '--auto', 'off', '--write')
        before = calls.read_bytes()
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        self.assertIn('未扫描', self.cli(*scan))
        self.assertEqual(before, calls.read_bytes())
        self.assertTrue(self.data('--worktree')['items'])
        self.cli('project', '--auto', 'inherit', '--write')
        self.assertEqual(self.cli('auto-status').strip(), 'on')
        self.assertIn('未扫描', self.cli(*scan, '--no-personal'))
        self.cli('configure', '--auto', 'off', '--write')
        self.assertEqual(self.cli('auto-status').strip(), 'off')

    def test_after_edit_no_tools(self):
        self.tools = []
        self.cli('configure', '--auto', 'on', '--write')
        self.write('a.py', function('f', 18))
        scan = ['--worktree', '--after-edit', 'auto', '--path', 'a.py']
        self.assertIn('未扫描', self.cli(*scan, status=1))
        self.tools = ['--pmd', self.tool, '--ruff', self.root / 'missing']
        self.assertEqual(self.data(*scan, status=1), {'skipped': 'missing-tools'})
        self.tools = ['--lizard', self.tool]
        data = self.data(*scan, status=1)
        self.assertEqual(data['versions'], {'lizard': '1.2.3'})
        self.assertEqual(data['counts']['gap'], 1)

    def test_after_edit_recheck(self):
        self.cli('configure', '--auto', 'on', '--write')
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from complexity import options, report, configure
from lib.complexity.edit import capture
args = options(['--worktree', '--after-edit', 'once', '--path', 'x.py'])
configure(['--auto', 'off', '--write'])
for operation in (capture, report):
    try:
        operation(args)
    except ValueError as error:
        assert '未启用' in str(error)
    else:
        raise AssertionError('stale opt-in')
"""
        subprocess.run([sys.executable, '-IB', '-c', code, self.script.parent], cwd=self.repo,
                       env=dict(os.environ, HOME=str(self.root)), check=True)

    def test_branch_review_edit_scope(self):
        self.cli('project', '--auto', 'on', '--coverage-json', 'report.json', '--python-root', '.', '--write')
        self.write('src/x.py', function('f', 12))
        code = """
import os, sys, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from complexity import options, report, project
from lib.complexity.edit import capture

def rejected(args):
    with patch('lib.complexity.report.collect', side_effect=AssertionError('report read sources')), \\
         patch('lib.complexity.edit.collect', side_effect=AssertionError('capture read sources')):
        for operation in (capture, report):
            try:
                operation(args)
            except ValueError as error:
                assert '重新' in str(error), str(error)
            else:
                raise AssertionError('accepted stale scope')

argv = sys.argv[2:]
args = options(argv + ['--confirm-coverage'])
assert 'src/x.py' in capture(args)
project(['--coverage-json', '-', '--write'])
rejected(args)
config = Path.cwd().parent/'once.json'
config.write_text(json.dumps(dict(root=str(Path.cwd()))))
args = options(argv + ['--config', str(config)])
config.write_text(json.dumps(dict(root=str(Path.cwd()), exclude=['src'])))
rejected(args)
args = options(argv)
project(['--exclude', 'src', '--write'])
rejected(args)
args = options(argv)
os.chdir(Path.cwd().parent/'other')
rejected(args)
"""
        other = self.root / 'other'
        other.mkdir()
        self.cli('configure', '--auto', 'on', '--write')
        subprocess.run([sys.executable, '-IB', '-c', code, self.script.parent, *self.tools,
                        '--worktree', '--after-edit', 'auto', '--path', 'src/x.py'],
                       cwd=self.repo, env=dict(os.environ, HOME=str(self.root)), check=True,
                       stdout=subprocess.PIPE)
