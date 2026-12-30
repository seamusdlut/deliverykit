"""Offline B2 fixtures. Tools return synthetic observations, never parse project code."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]
CLI = KIT / 'tools/complexity.py'
STUB = r"""
import sys, csv, json
from pathlib import Path
args=sys.argv[1:]
if '--version' in args:
    print('1.2.3')
    sys.exit()
assert not (Path.cwd()/'.git').exists()
if '--csv' in args:
    for p in map(Path,args[2:]):
        assert p.is_absolute() and Path.cwd() in p.parents
        for line,row in enumerate(p.read_text().splitlines(),1):
            if row.startswith(('def ','int ')):
                name=row.split()[1].split('(')[0]
                cc,nloc,param=map(int,row.split('#')[-1].split(','))
                csv.writer(sys.stdout).writerow([nloc,cc,30,param,1,'-',p,name,name+'(\nsecret)',line,line])
elif args[0]=='cpd':
    paths=list(Path(args[-1]).glob('*'))
    root='<pmd-cpd>'+''.join('<file path="%s"/>'%p for p in paths)
    if len(paths)>1:
        root+='<duplication tokens="101">'+''.join('<file path="%s" line="1"/>'%p for p in paths)+'</duplication>'
    print(root+'</pmd-cpd>')
    sys.exit(4 if len(paths)>1 else 0)
elif '--isolated' in args:
    hits=[]
    for p in Path(args[-1]).glob('*'):
        text=p.read_text()
        if 'defined = 1' in text:continue
        for line,row in enumerate(text.splitlines(),1):
            if 'print(defined)' in row:
                hits.extend([dict(code='F821',filename=str(p),location=dict(row=line,column=1))]*2)
    print(json.dumps(hits))
    sys.exit(bool(hits))
else:
    files=[]; errors=[]
    for p in Path(args[-1]).glob('*'):
        if 'broken' in p.read_text():errors.append(dict(filename=str(p)))
        if 'finally' in p.read_text():
            files.append(dict(filename=str(p),violations=[dict(rule='ReturnFromFinallyBlock',beginline=1,begincolumn=1)]))
    print(json.dumps(dict(files=files,processingErrors=errors,configurationErrors=[])))
    sys.exit(5 if errors else 4 if files else 0)
"""


def function(name, cc, nloc=1, param=0):
    return f'def {name}(): return 1 #{cc},{nloc},{param}\n'


class ComplexityChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.tool = self.root / 'scanner'
        self.tool.write_text('#!' + sys.executable + '\n' + STUB)
        self.tool.chmod(0o700)
        self.tools = ['--lizard', self.tool, '--ruff', self.tool, '--pmd', self.tool]
        self.git('init', '-q')
        self.write('README', 'start')
        self.commit()

    def git(self, *args):
        return subprocess.check_output(
            [
                'git',
                '-c',
                'user.name=B2',
                '-c',
                'user.email=b2@example.invalid',
                '-c',
                'commit.gpgsign=false',
                '-c',
                'core.hooksPath=/dev/null',
                *args,
            ],
            cwd=self.repo,
        )

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')

    def write(self, name, text):
        p = self.repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def cli(self, *args, status=0):
        proc = subprocess.run(
            [sys.executable, '-IB', CLI, *self.tools, *args], cwd=self.repo, capture_output=True, text=True
        )
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout[:500])
        self.assertNotIn('secret', proc.stdout)
        return proc.stdout

    def data(self, *args, status=0):
        return json.loads(self.cli(*args, '--json', status=status))

    def test_thresholds(self):
        self.write(
            'a.py', ''.join(function('f' + str(i), cc) for i, cc in enumerate([8, 10, 25, 25, 25, 40]))
        )
        self.commit()
        self.write(
            'a.py',
            ''.join(
                function('f' + str(i), cc) for i, cc in enumerate([10, 11, 27, 25, 16, 40, 10, 11])
            ).replace('f3(): return 1', 'f3(): return 2'),
        )
        data = self.data('--worktree')
        self.assertEqual({i['name'] for i in data['items'] if i['kind'] == 'alert'}, {'f1', 'f2', 'f7'})
        self.assertEqual(data['counts']['existing'], 1)
        self.assertEqual(data['counts']['improved'], 1)
        self.assertFalse(any(f['after']['name'] == 'f5' for f in data['functions']))

    def test_modes(self):
        self.write('sub[1]/a.py', function('a', 40))
        self.write('sub1/b.py', function('other', 19))
        self.commit()
        self.write('sub[1]/a.py', function('a', 42))
        self.git('add', '.')
        self.write('sub[1]/a.py', function('a', 40))
        self.write('new.py', function('new', 11))
        (self.repo / 'outside.py').symlink_to(self.root / 'absent')
        self.assertEqual(self.data('--snapshot', '--path', 'sub[1]')['items'][0]['after'], 40)
        self.assertIn('无净变化', self.cli('--worktree', '--path', 'sub[1]'))
        self.assertEqual(self.data('--worktree', '--path', 'new.py')['counts'], {'review': 1})
        self.assertFalse(self.data('--target', 'HEAD')['items'])
        self.cli('--worktree', '--path', 'outside.py', status=2)
        self.cli('--worktree', '--path', '../', status=2)
        self.cli('--target', 'missing', status=2)
        self.cli('--worktree', '--duplicates', status=2)

    def test_moves(self):
        self.write('a.py', function('same', 15))
        self.commit()
        self.git('mv', 'a.py', 'b.py')
        work = self.data('--worktree')
        self.commit()
        branch = self.data('--target', 'HEAD~1')
        self.assertEqual(work['items'], branch['items'])
        self.assertEqual(branch['counts'], {'review': 2})
        self.assertEqual({i['path'] for i in work['items']}, {'a.py', 'b.py'})

    def test_diagnostics(self):
        self.write('a.py', 'defined = 1\nprint(defined)\n')
        self.write('b.py', 'print(defined)\n')
        self.commit()
        self.write('a.py', 'print(defined)\n')
        self.write('b.py', '\nprint(defined)\n')
        self.write('C.java', '// finally\n')
        data = self.data('--worktree')
        self.assertEqual(data['counts'], {'alert': 2, 'existing': 1})
        self.write('D.java', '// broken\n')
        self.tools[3] = self.root / 'missing'
        data = self.data('--worktree', status=1)
        self.assertEqual(data['counts'], {'gap': 2, 'alert': 1})
        self.assertIn('ReturnFromFinallyBlock', str(data))

    def test_duplicate_paths(self):
        for name in ('a/1.py', 'a/2.py', 'b/1.py'):
            self.write(name, function('small', 10, 50, 5) + function('large', 11, 51, 6))
        self.commit()
        data = self.data('--snapshot', '--path', 'a', '--duplicates')
        self.assertEqual(data['statistics']['python']['exceeded'], dict(CC=2, NLOC=2, PARAM=2))
        self.assertEqual(data['duplicate_groups'], 1)
        self.assertEqual(len(data['functions']), 4)
        self.assertNotIn('b/1.py', str(data))

    def test_budget_and_query(self):
        self.write(
            'x\n\x01' + 'a' * 160 + '.py', ''.join(function('f' + str(i), 11 + i) for i in range(2000))
        )
        self.commit()
        before = self.git('status', '--porcelain')
        data = self.data('--snapshot')
        self.assertEqual(len(data['items']), 2000)
        rid = data['result']
        text = self.cli('--snapshot')
        self.assertEqual(text, self.cli('--snapshot', '--summary'))
        self.assertLessEqual(len(text), 2000)
        self.assertEqual(len(text.splitlines()), 7)
        self.assertTrue(all(len(line) <= 200 for line in text.splitlines()[1:6]))
        self.assertIn('剩余 1995', text)
        self.assertNotIn('\x01', text)
        self.assertIn('2010', self.cli('--snapshot', '--rule', 'CC', '--top', '10'))
        self.assertIn('Q006', self.cli('--snapshot', '--offset', '5', '--limit', '1', '--result', rid))
        self.assertIn('返回 0', self.cli('--snapshot', '--offset', '2000', '--result', rid))
        self.assertIn('Q006', self.cli('--snapshot', '--detail', 'Q006', '--result', rid))
        self.assertEqual(before, self.git('status', '--porcelain'))
        self.cli('--snapshot', '--limit', '0', status=2)
        self.cli('--snapshot', '--offset', '-1', status=2)
        self.cli('--snapshot', '--summary', '--limit', '2', status=2)
        self.write('another.py', function('f', 23))
        rid = self.data('--worktree')['result']
        self.write('another.py', function('f', 24))
        self.cli('--worktree', '--detail', 'Q001', '--result', rid, status=2)

    def test_empty_and_missing(self):
        self.assertIn('无净变化', self.cli('--worktree'))
        self.write('README', 'change')
        self.assertIn('没有适用', self.cli('--worktree'))
        self.assertIn('无匹配', self.cli('--snapshot', '--path', 'absent'))
        self.write('Rec.java', 'record Rec(int x) { Rec { } }')
        self.assertIn('紧凑构造器', self.cli('--worktree', status=1))
        self.tools = []
        self.assertIn('不可用', self.cli('--worktree', status=1))

    def test_ambiguity_and_split(self):
        self.write('a.py', function('old', 22) + function('same', 14) + function('same', 15))
        self.commit()
        self.write(
            'a.py', function('old', 8) + function('helper', 8) + function('same', 16) + function('same', 15)
        )
        data = self.data('--worktree')
        self.assertNotIn('improved', data['counts'])
        self.assertTrue(any(f['ambiguous'] for f in data['functions']))
        self.assertEqual(data['items'][0]['kind'], 'review')

    def test_drift_and_tool_failure(self):
        self.write('code.py', function('v', 12))
        self.tool.write_text(
            '#!'
            + sys.executable
            + '\n'
            + STUB.replace(
                'assert not (Path.cwd()',
                f'Path({str(self.repo / "code.py")!r}).write_text("pass")\nassert not (Path.cwd()',
            )
        )
        self.assertIn('工作区读取期间变化', self.cli('--worktree', status=1))
        self.tool.write_text(
            '#!'
            + sys.executable
            + '\nimport sys\nprint("1.0.0" if "--version" in sys.argv else "secret")\n'
        )
        self.assertIn('解析失败', self.cli('--worktree', status=1))

    def test_branch_no_source_and_isolation(self):
        self.write('docs/file.md', 'text')
        self.commit()
        self.assertIn('没有适用', self.cli('--target', 'HEAD~1'))
        self.write('a.py', function('a', 12))
        self.write('b.py', function('b', 13))
        self.commit()
        self.assertEqual(self.data('--target', 'HEAD~1', '--path', 'a.py')['counts'], {'review': 1})
        self.assertEqual(
            self.data('--target', 'HEAD~1', '--path', 'a.py', '--path', 'b.py')['counts'], {'review': 2}
        )
        self.tools = self.tools[:4]
        self.assertEqual(self.data('--snapshot')['counts'], {'observe': 2})

    def test_decorator_and_language_isolation(self):
        self.write('x.py', '@before\n' + function('f', 14))
        self.write('A.java', 'int old() {} #2,1,0\n')
        self.commit()
        self.write('x.py', '@after\n' + function('f', 14) + function('added', 11))
        self.write('A.java', '')
        data = self.data('--worktree')
        self.assertEqual(data['counts'], {'existing': 1, 'alert': 1, 'deleted': 1})
