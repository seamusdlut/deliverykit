"""Offline B2–B6 fixtures. Tools return synthetic observations, never parse project code."""

import json
import re
import shutil
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]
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
            row=row.lstrip()
            if row.startswith(('def ','int ')):
                name=row.split()[1].split('(')[0]
                cc,nloc,param=map(int,row.split('#')[-1].split(','))
                csv.writer(sys.stdout).writerows([[nloc,cc,30,param,1,'-',p,name,name+'(\nsecret)',line,line]]*2)
elif args[0]=='cpd':
    paths=list(Path(args[-1]).glob('*'))
    root='<pmd-cpd>'+''.join('<file path="%s"/>'%p for p in paths)
    paths=[p for p in paths if 'unique fixture' not in p.read_text()]
    if len(paths)>1:
        root+='<duplication tokens="101">'+''.join('<file path="%s" line="1"/>'%p for p in paths)+'</duplication>'
    print(root+'</pmd-cpd>')
    sys.exit(4 if len(paths)>1 else 0)
elif '--isolated' in args or '--config' in args:
    hits=[]
    if '--config' in args:
        config=Path(args[args.index('--config')+1])
        assert config.parent==Path.cwd().parent
        assert 'select = ["F"]' in config.read_text() and 'unsafe' not in config.read_text()
        paths=map(Path,args[args.index('json')+1:])
    else:
        paths=Path(args[-1]).glob('*')
    for p in paths:
        text=p.read_text()
        if 'defined = 1' in text:continue
        for line,row in enumerate(text.splitlines(),1):
            if 'F631' in ' '.join(args) and 'assert (1, 2)' in row:
                hits.append(dict(code='F631',filename=str(p),location=dict(row=line,column=1)))
            if 'print(x,y)' in row:
                col=9 if 'x=1' in text else 7
                hits.append(dict(code='F821',filename=str(p),location=dict(row=line,column=col)))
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
        # Machine preferences live beside the KIT, independently of HOME.
        shutil.copytree(KIT / 'tools', self.root / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
        self.script = self.root / 'tools/complexity.py'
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

    def cli(self, *args, status=0, stdin=None):
        command = [*args, *self.tools] if args[0] in ('configure', 'decision') else [*self.tools, *args]
        if args[0] in ('project', 'install', 'auto-status'):
            command = list(args)
        proc = subprocess.run(
            [sys.executable, '-IB', self.script, *command], cwd=self.repo, capture_output=True, text=True, input=stdin,
            env=dict(os.environ, HOME=str(self.root))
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
        self.assertLessEqual(len(self.cli('--snapshot', '--max-cc', '1' * 2100)), 2000)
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

    def test_diagnostic_identity_and_side(self):
        self.write('old.py', 'print(defined)\n')
        self.write('names.py', 'x=1\nprint(x,y)\n')
        self.write('other.py', 'pass\n')
        self.commit()
        self.git('mv', 'old.py', 'new.py')
        self.write('names.py', 'y=1\nprint(x,y)\n')
        self.write('other.py', 'pass\nprint(defined)\n')
        data = self.data('--worktree')
        hits = data['items']
        self.assertEqual({r['kind'] for r in hits if r['path'] in ('old.py','new.py')}, {'review'})
        self.assertEqual({(r['column'],r['kind']) for r in hits if r['path']=='names.py'},
                         {(9,'deleted'),(7,'alert')})
        self.assertEqual(data['statistics']['python']['diagnostics'], {'F821':3})
        self.assertEqual(self.data('--worktree','--path','other.py')['counts'], {'review':1})

    def test_qualified_names_and_extraction(self):
        self.write('class.py', 'class A:\n    '+function('save',25))
        self.write('split.py', function('main',21)+'x = 1\n')
        self.commit()
        self.write('class.py', 'class B:\n    '+function('save',11))
        self.write('split.py', 'def main(): return helper() #1,1,0\nx = 1\n'+function('helper',20))
        rows = self.data('--worktree')['items']
        self.assertEqual({r['name'] for r in rows if r['kind']=='review'}, {'A.save', 'B.save', 'main', 'helper'})
        self.assertFalse(any(r['kind']=='improved' for r in rows))

    def test_missing_linter_preserves_measurements(self):
        self.write('x.py',function('f',10))
        self.commit()
        self.write('x.py',function('f',11))
        self.tools = self.tools[:2]
        data = self.data('--worktree',status=1)
        self.assertEqual(data['counts'], {'gap':1,'alert':1})
        self.assertEqual(data['functions'][0]['delta']['CC'],1)

    def audited_worktree(self, status):
        # Observe transient accesses invisible to a before/after git status check.
        script = """import os, runpy, sys
def audit(name, args):
    if name != 'open' or not isinstance(args[0], str):
        return
    if args[0] == 'other.bin':
        raise AssertionError('opened unrelated file')
    if args[2] & os.O_CREAT and os.path.abspath(args[0]).startswith(os.getcwd()+'/'):
        raise AssertionError('created a file in project')
sys.addaudithook(audit)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        proc = subprocess.run(
            [sys.executable, '-IB', '-c', script, self.script, '--worktree', *self.tools],
            cwd=self.repo, capture_output=True, text=True, env=dict(os.environ, HOME=str(self.root)),
        )
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout

    def test_no_temporary_probe_in_project(self):
        self.write('a.py', function('f', 11))
        with patch.dict(os.environ, TMPDIR=str(self.repo)):
            self.assertIn('临时目录', self.audited_worktree(2))

    def test_read_scope(self):
        self.write('other.bin', 'outside')
        self.write('src/x.py', function('f', 10))
        self.assertIn('1 函数', self.audited_worktree(0))

    def test_parent_replaced_after_directory_open(self):
        sys.path.insert(0, str(KIT / 'tools'))
        try:
            import complexity_scope
        finally:
            sys.path.pop(0)
        self.write('src/a.py', 'inside')
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'a.py').write_text('outside')
        original = os.open

        def swap(name, flags, **kwargs):
            fd = original(name, flags, **kwargs)
            if name == 'src':
                Path('src').rename('old')
                Path('src').symlink_to(outside, target_is_directory=True)
            return fd

        cwd = Path.cwd()
        try:
            os.chdir(self.repo)
            with patch.object(os, 'open', swap):
                self.assertEqual(complexity_scope.working_file('src/a.py'), b'inside')
            with self.assertRaises(OSError):
                complexity_scope.working_file('src/a.py')
        finally:
            os.chdir(cwd)

    def decide(self, data, *scan, index=0, state='accepted', status=0, extra=()):
        return self.cli('decision', 'set', data['items'][index]['id'], *scan,
                        '--result', data['result'], '--write', '--state', state, '--reason',
                        '已核实测试边界', *extra, status=status).split()[0]

    def test_settings(self):
        local = self.root / '.deliverykit.local.json'
        local.write_text('{"hosts":["codex"]}')
        self.cli('configure', '--auto', 'on', status=2)
        self.cli('configure', '--auto', 'on', '--max-cc', '11', '--write')
        self.tools = []
        self.write('src/pkg/a.py', function('f', 13))
        self.write('other/b.py', function('g', 16))
        prefs = self.root / 'prefs.json'
        config = dict(root=str(self.repo), maxCC=15, paths=['src/pkg'])
        prefs.write_text(json.dumps(config))
        scan = ['--worktree', '--config', prefs, '--path', 'src']
        self.assertEqual(self.data(*scan)['items'], [])
        data = self.data(*scan, '--max-cc', '12')
        self.assertEqual(data['paths'], ['src/pkg'])
        self.assertEqual(data['counts'], {'review': 1})
        self.assertEqual(self.data('--worktree')['thresholds']['CC'], 11)
        self.assertEqual(self.data('--worktree', '--no-personal', status=1)['thresholds']['CC'], 10)
        self.cli('--worktree', '--config', prefs, '--path', 'other', status=2)
        for bad in [dict(root='/'), dict(maxCC=True), dict(paths=[]), dict(paths=['../']),
                    dict(ruff='/tmp/ruff')]:
            prefs.write_text(json.dumps({**config, **bad}))
            self.cli(*scan, '--max-cc', '12', status=2)
        loop = self.root / 'loop'
        loop.symlink_to(loop)
        self.cli('--worktree', '--config', loop, status=2)
        self.cli('configure', '--auto', 'off', '--write')
        settings = json.loads(local.read_text())
        self.assertFalse(settings['complexity']['auto'])
        self.assertEqual(settings['hosts'], ['codex'])

    def test_personal_reuse(self):
        self.write('src/a.py', function('f', 8))
        self.commit()
        self.write('src/a.py', function('f', 15))
        scan = ['--worktree', '--path', 'src']
        data = self.data(*scan)
        self.cli('decision', 'set', 'Q001', *scan, '--result', data['result'], status=2)
        self.assertFalse((self.root / '.deliverykit').exists())
        rid = self.decide(data, *scan)
        self.assertIn(rid, self.cli('decision', 'list', '--path', 'src', '--rule', 'CC'))
        self.assertNotIn(rid, self.cli('decision', 'list', '--path', 'other'))
        self.assertNotIn('Q001', self.cli(*scan))
        self.assertIn('已接受', self.cli(*scan, '--show-all'))
        self.assertIn('Q001', self.cli(*scan, '--ignore-decisions'))
        self.write('src/a.py', '\n' + function('f', 15))
        self.assertEqual(self.data(*scan)['quiet'], 1)
        self.assertEqual(self.data(*scan, '--max-cc', '13')['quiet'], 0)
        for source in (function('f', 18), function('f', 15).replace('return 1', 'return 2')):
            self.write('src/a.py', source)
            self.assertEqual(self.data(*scan)['quiet'], 0)
        self.decide(data, *scan, status=2)
        self.write('src/a.py', function('f', 15))
        self.commit()
        self.assertEqual(self.data('--snapshot')['quiet'], 1)
        self.assertEqual(self.data('--target', 'HEAD~1')['quiet'], 1)
        original = self.repo
        self.git('worktree', 'add', '-q', '--detach', self.root / 'linked')
        self.repo = self.root / 'linked'
        self.assertEqual(self.data('--snapshot')['quiet'], 1)
        self.git('clone', '-q', str(original), str(self.root / 'copy'))
        self.repo = self.root / 'copy'
        self.assertEqual(self.data('--snapshot')['quiet'], 0)
        self.repo = original
        self.tool.write_text(self.tool.read_text().replace('1.2.3', '2.0.0'))
        self.assertEqual(self.data('--snapshot')['quiet'], 0)

    def test_personal_paging_and_corruption(self):
        self.write('a.py', 'print(defined)\n' + ''.join(function('f'+str(i), 15) for i in range(7)))
        scan = ['--worktree']
        data = self.data(*scan)
        self.decide(data, *scan, state='deferred', status=2)
        self.decide(data, *scan, state='deferred', extra=['--until','2000-01-01T00:00:00Z'], status=2)
        rid = self.decide(data, *scan, state='false-positive')
        self.write('a.py', '\n' + (self.repo / 'a.py').read_text())
        data = self.data(*scan)
        self.assertEqual(data['quiet'], 1)
        self.assertEqual(data['counts']['alert'], 8)
        self.assertIn('匹配 7', self.cli(*scan))
        self.assertIn('--show-all --offset 5', self.cli(*scan, '--show-all'))
        self.cli('decision', 'revoke', 'Q001', '--write', status=2)
        self.cli('decision', 'revoke', rid, '--write')
        self.cli(*scan, '--offset', '5', '--result', data['result'], status=2)
        self.decide(self.data(*scan), *scan, state='deferred', extra=['--until','2099-01-01T00:00:00Z'])
        path = next((self.root / '.deliverykit/complexity').glob('*.json'))
        self.assertNotIn('print(defined)', path.read_text())
        before = self.data(*scan)
        self.assertEqual(before['quiet'], 1)
        sys.path.insert(0, str(KIT / 'tools'))
        try:
            from review_scope import digest
        finally:
            sys.path.pop(0)
        store = json.loads(path.read_text())
        for r in store['records'].values():
            if r['state'] == 'deferred':
                r['until'] = '2000-01-01T00:00:00Z'
        store['checksum'] = digest([path.name, store['records']])
        path.write_text(json.dumps(store))
        self.assertEqual(self.data(*scan)['quiet'], 0)
        self.cli(*scan, '--offset', '5', '--result', before['result'], status=2)
        store['records'] = {'D1': {}}
        store['checksum'] = digest([path.name, store['records']])
        path.write_text(json.dumps(store))
        self.assertEqual(self.data(*scan, status=1)['decisions'], 'incomplete')
        path.write_text('{}')
        self.assertIn('处置匹配不完整', self.cli(*scan, status=1))
        self.assertEqual(self.data(*scan, status=1)['quiet'], 0)
        self.assertEqual(path.read_text(), '{}')
        self.cli(*scan, '--ignore-decisions')

    def test_personal_close(self):
        self.write('a.py', function('f', 15))
        scan = ['--worktree']
        rid = self.decide(self.data(*scan), *scan)
        self.write('a.py', function('f', 8))
        partial = self.data(*scan, '--path', 'a.py')
        self.cli('decision', 'resolve', rid, *scan, '--path', 'a.py', '--write',
                 '--result', partial['result'], status=2)
        fixed = self.data(*scan)
        self.assertEqual(fixed['closable'], [rid])
        self.cli('decision', 'resolve', rid, *scan, '--write', '--result', fixed['result'])
        self.write('a.py', function('f', 15))
        self.assertEqual(self.data(*scan)['quiet'], 0)
        self.write('a.py', function('f', 15) * 2)
        self.decide(self.data(*scan), *scan, status=2)

    def test_personal_java_cpd(self):
        for name in ['A.java','B.java']:
            self.write(name, '// finally\n')
        self.commit()
        scan = ['--snapshot', '--duplicates']
        self.decide(self.data(*scan), *scan)
        rid = self.decide(self.data(*scan), *scan, index=2)
        self.assertEqual(self.data(*scan)['quiet'], 2)
        self.write('B.java', '// finally changed\n')
        self.commit()
        self.assertEqual(self.data(*scan)['quiet'], 1)
        self.write('0.java', '// finally changed\n')
        self.commit()
        changed = self.data(*scan)
        self.assertNotIn(rid, changed['closable'])
        self.cli('decision', 'resolve', rid, *scan, '--result', changed['result'], '--write', status=2)

    def test_diagnostic_moved_between_existing_files(self):
        self.write('a.py', 'print(defined)\n')
        self.write('b.py', 'pass\n')
        self.commit()
        self.write('a.py', 'pass\n')
        self.write('b.py', 'print(defined)\n')
        self.assertEqual(self.data('--worktree')['counts'], {'review': 2})

    def test_decision_ref_drift(self):
        self.write('x.py', function('f', 15))
        self.commit()
        data = self.data('--snapshot')
        old = self.git('rev-parse', 'HEAD~1').decode().strip()
        move = f"import subprocess; subprocess.check_call(['git','-C',{str(self.repo)!r},'update-ref','HEAD',{old!r}])"
        self.tool.write_text(self.tool.read_text().replace("    print('1.2.3')", "    "+move+"\n    print('1.2.3')"))
        self.decide(data, '--snapshot', status=2)
        self.assertFalse((self.root / '.deliverykit').exists())

    def count_tools(self):
        self.tool.write_text(self.tool.read_text().replace('args=sys.argv[1:]', """
with Path(__file__).with_name('calls').open('a') as log:
    print(sys.argv[1], file=log)
args=sys.argv[1:]"""))
        return self.root / 'calls'

    def test_interactive(self):
        calls = self.count_tools()
        self.write('many.py', ''.join(function('f' + str(i), 11 + i) for i in range(2000)))
        self.commit()
        queries = ['--offset %d --limit 5' % i for i in range(5, 2000, 5)]
        queries[20:20] = ['--detail Q002', '--path /', '--json', 'decision set', '--ruff /',
                          '--result old --offset 5', '--help', '--limit 0']
        text = self.cli('--snapshot', '--interactive', stdin='\n'.join(queries))
        self.assertEqual(text.count('返回 5'), 400)
        self.assertEqual(text.count('只接受筛选'), 5)
        self.assertIn('结果已变化', text)
        self.assertEqual(text.count('Q002 '), 2)
        self.assertEqual(calls.read_text().count('--csv'), 1)
        self.assertEqual(len(calls.read_text().splitlines()), 4)
        self.cli('--snapshot', '--interactive', '--json', status=2)

    def test_resume(self):
        self.write('f.py', ''.join(function('f%d'%i, 20) for i in range(13)))
        first = self.cli('--worktree', '--interactive', '--show-all',
                         stdin='--show-all --offset 5\nexit\n--detail Q013')
        self.assertNotIn('Q013', first)
        rid = re.search(r'--result (\w+)', first)[1]
        resume = ['--worktree', '--result', rid, '--offset', '10', '--show-all']
        last = self.cli(*resume)
        self.assertIn('返回 3', last)
        self.assertEqual(re.findall(r'^Q\d+', first+last, re.M), ['Q%03d'%i for i in range(1,14)])
        self.write('f.py', function('f', 14))
        self.cli(*resume, status=2)
        self.cli('decision', 'set', 'Q001', '--worktree', '--result', rid, '--state', 'accepted',
                 '--reason', '过期', '--write', status=2)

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
from complexity_edit import capture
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
import complexity_install as installer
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
from complexity_edit import capture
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

    def python_report(self, branches=True):
        # The branch at line 2 jumps to line 4, skipping the rejection.
        row = dict(executed_lines=[1, 2, 4, 5], missing_lines=[3], excluded_lines=[],
                   summary=dict(covered_lines=4, missing_lines=1, num_statements=5))
        if branches:
            row.update(executed_branches=[[2, 4]], missing_branches=[[2, 3]])
            row['summary'].update(num_branches=2, covered_branches=1, missing_branches=1)
        self.write('report.json', json.dumps(dict(meta=dict(format=3, branch_coverage=branches),
                                                  files={'quota.py': row})))
        return ['--path', 'src', '--coverage-json', 'report.json', '--python-root', 'src', '--confirm-coverage']

    def test_b6_coverage(self):
        self.write('src/quota.py', 'a=1\nb=2\nc=3\nd=4\ne=5\n')
        self.commit()
        args = self.python_report()
        data = self.data('--snapshot', *args)
        result = data['coverage']['python']
        self.assertEqual(result['line'], dict(covered=4, total=5, threshold=80, status='met'))
        self.assertEqual(result['branch'], dict(covered=1, total=2, threshold=70, status='below'))
        self.assertEqual([r['line'] for r in data['items']], [2, 3])
        self.assertIn('分支 1/2', self.cli('--snapshot', *args, '--detail', 'Q001', '--result', data['result']))
        self.write('src/quota.py', 'a=2\nb=2\nc=4\nd=4\ne=6\n')
        diff = self.data('--worktree', *args)['coverage']['python']
        self.assertEqual(diff['line'], dict(covered=2, total=3, threshold=90, status='below'))
        self.assertEqual(diff['branch']['status'], 'na')
        self.git('branch', 'base')
        self.commit()
        self.assertEqual(self.data('--target', 'base', *args)['coverage']['python'], diff)
        self.write('src/quota.py', 'a=2\nb=3\nc=4\nd=4\ne=6\n')
        self.assertEqual(self.data('--worktree', *args)['coverage']['python']['branch']['total'], 2)
        no_branch = self.data('--snapshot', *self.python_report(False), status=1)['coverage']['python']
        self.assertEqual(no_branch['line']['status'], 'met')
        self.assertIsNone(no_branch['branch']['total'])
        self.cli('--snapshot', *args, '--detail', 'Q001', '--result', data['result'], status=2)

    def test_b6_java(self):
        self.write('src/demo/A.java', 'class A {\n long n;\n}\n')
        self.commit()
        xml = ('<!DOCTYPE report PUBLIC "-//JACOCO//DTD Report 1.1//EN" "report.dtd">'
               '<report name="test"><package name="demo"><sourcefile name="A.java">'
               '<line nr="2" mi="2" cb="0" mb="2"/><counter type="LINE" covered="0" missed="1"/>'
               '<counter type="BRANCH" covered="0" missed="2"/></sourcefile></package></report>')
        self.write('jacoco.xml', xml)
        args = ['--snapshot', '--path', 'src', '--jacoco', 'jacoco.xml', '--java-root', 'src', '--confirm-coverage']
        result = self.data(*args)['coverage']['java']
        self.assertEqual(result['line'], dict(covered=0, total=1, threshold=80, status='below'))
        self.assertEqual(result['branch']['total'], 2)
        for invalid in [xml.replace('nr="2"', 'nr="5"'), xml.replace('missed="1"', 'missed="0"'),
                        '<!DOCTYPE report [<!ENTITY bad "secret">]><report/>', '<report/>']:
            self.write('jacoco.xml', invalid)
            self.assertEqual(self.data(*args, status=1)['coverage']['java']['line']['status'], 'unknown')

    def test_b6_scope_and_confirmation(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('other/quota.py', 'n=1\n'*5)
        self.commit()
        args = self.python_report()
        for opts in [args[:-1], [*args[:-2], 'other', '--confirm-coverage']]:
            result = self.data('--snapshot', *opts, status=1)['coverage']['python']
            self.assertEqual(result['line']['status'], 'unknown')
        self.write('report.json', '{"files":{},"files":{}}')
        self.data('--snapshot', *args, status=1)
        (self.repo/'report.json').unlink()
        (self.repo/'report.json').symlink_to(self.root/'scanner')
        self.data('--snapshot', *args, status=1)
        self.cli('--snapshot', *args, '--no-coverage', status=2)
        self.cli('--snapshot', *args, '--min-line', '101', status=2)
        self.cli('--snapshot', '--coverage-json', '../report', '--python-root', '.', status=2)
        self.assertNotIn('coverage', self.data('--snapshot'))

    def test_b6_bindings(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.commit()
        args = self.python_report()
        self.cli('configure', '--min-line', '0', '--write')
        self.cli('project', *args[2:-1], '--min-line', '91', '--test-path', 'tests', '--write')
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        result = self.data('--snapshot', '--confirm-coverage', '--min-line', '70')
        self.assertEqual(result['coverage']['python']['line']['threshold'], 91)
        self.assertNotIn('coverage', self.data('--snapshot', '--path', 'src'))
        self.assertNotIn('coverage', self.data('--snapshot', '--no-coverage'))
        self.assertEqual(self.data('--worktree', '--after-edit', 'auto', '--path', 'src/quota.py'),
                         {'skipped': 'disabled'})
        self.cli('project', '--auto', 'on', '--write')
        self.write('src/quota.py', 'n=2\n'*5)
        self.write('tests/extra.py', 'assert (1, 2)\n')
        result = self.data('--worktree', '--after-edit', 'auto', '--path', 'src/quota.py', '--confirm-coverage')
        self.assertEqual(result['test_checks']['files'], 0)
        self.assertEqual(result['coverage']['python']['line']['total'], 5)
        self.cli('project', '--coverage-json', '-', '--test-path', '-', '--write')
        self.assertNotIn('coverage', self.data('--snapshot'))

    def test_b6_change_signals(self):
        self.write('tests/test_old.py', 'def test_old():\n    assert True\n')
        self.write('tests/test_keep.py', 'def test_keep():\n    assert True\n')
        self.write('pom.xml', '<project/>')
        self.commit()
        (self.repo/'tests/test_old.py').rename(self.repo/'tests/test_new.py')
        self.write('tests/test_keep.py', '@pytest.mark.skip\ndef test_keep():\n    pass\n')
        self.write('tests/test_more.py', 'assert (1, 2)\n')
        self.write('pom.xml', '<excludes>secret</excludes>')
        self.tools = ['--ruff', self.tool]
        opts = ['--worktree', '--test-path', 'tests', '--test-config', 'pom.xml']
        data = self.data(*opts)
        self.assertEqual(data['test_checks']['moves'], {'tests/test_old.py': 'tests/test_new.py'})
        self.assertEqual(data['test_checks']['changes'], 3)
        self.assertEqual(data['test_checks']['diagnostics'], 1)
        self.assertEqual(set(data['versions']), {'ruff'})
        self.assertEqual(data['statistics'], {})
        self.assertIn('F631', self.cli(*opts))
        self.tools = []
        self.assertEqual(self.data(*opts, status=1)['test_checks']['changes'], 3)
        self.assertEqual(self.data('--worktree', '--test-config', 'pom.xml')['test_checks']['changes'], 1)
        self.cli('--snapshot', '--test-config', 'pom.xml', status=2)
        self.cli('--worktree', '--test-config', 'tests', status=2)

    def test_b6_boundary_evidence(self):
        # Full branch execution does not guarantee that either fault is observable.
        def apply(used, fault, writes):
            if used > 10 if fault == 'boundary' else used >= 10:
                if fault == 'side_effect':
                    writes.append(used)
                return 'rejected'
            writes.append(used)
            return 'ok'

        for fault in ('none', 'boundary', 'side_effect'):
            self.assertEqual([apply(n, fault, []) for n in (9, 11)], ['ok', 'rejected'])
            writes = []
            actual = apply(10, fault, writes)
            self.assertEqual((actual == 'rejected', writes == []),
                             {'none': (True, True), 'boundary': (False, False),
                              'side_effect': (True, False)}[fault])

    def test_b6_weighted_diff_and_partial(self):
        row = dict(executed_lines=list(range(1, 19)), missing_lines=[19, 20], excluded_lines=[21],
                   executed_branches=[[n, n+1] for n in range(1, 7)],
                   missing_branches=[[n, n+2] for n in range(1, 5)],
                   summary=dict(covered_lines=18, missing_lines=2, num_statements=20,
                                num_branches=10, covered_branches=6, missing_branches=4))
        doc = dict(meta=dict(format=3, branch_coverage=True), files={'new.py': row})
        self.write('src/new.py', 'n=1\n'*20 + 'n=2  # pragma: no cover\n')
        self.write('cov.json', json.dumps(doc))
        args = ['--worktree', '--path', 'src', '--coverage-json', 'cov.json',
                '--python-root', 'src', '--confirm-coverage', '--test-path', 'tests']
        result = self.data(*args)
        self.assertEqual(result['coverage']['python']['line']['status'], 'met')
        self.assertEqual(result['test_checks']['changes'], 1)
        summary = self.cli(*args)
        self.assertIn('18/20 90.0%', summary)
        self.assertIn('6/10 60.0%', summary)
        self.assertLessEqual(len(summary), 2000)
        self.assertLessEqual(len(re.findall('^Q[0-9]', summary, re.M)), 5)
        self.write('src/absent.py', 'n=2\n')
        partial = self.data(*args, status=1)['coverage']['python']
        self.assertEqual((partial['matched'], partial['files']), (1, 2))
        self.assertEqual(partial['line']['status'], 'unknown')
        self.assertEqual(partial['line']['total'], 20)
        with (self.repo/'cov.json').open('wb') as stream:
            stream.truncate(32*1024*1024+1)
        self.assertIsNone(self.data(*args, status=1)['coverage']['python']['line']['total'])

    def test_b6_move_and_ambiguity(self):
        self.write('src/original.py', 'n=1\n'*5)
        self.commit()
        args = self.python_report()
        (self.repo/'src/original.py').rename(self.repo/'src/quota.py')
        self.assertEqual(self.data('--worktree', *args)['coverage']['python']['line']['status'], 'na')
        self.write('src/copy.py', 'n=1\n'*5)
        self.assertEqual(self.data('--worktree', *args, status=1)['coverage']['python']['line']['status'], 'unknown')

    def test_b6_test_disposition(self):
        self.write('tests/test_a.py', 'assert (1, 2)\n')
        self.commit()
        args = ['--snapshot', '--test-path', 'tests']
        first = self.data(*args)
        self.cli('decision', 'set', 'Q001', *args, '--result', first['result'],
                 '--state', 'accepted', '--reason', 'synthetic example', '--write')
        self.assertEqual(self.data(*args)['quiet'], 1)
        self.write('tests/test_a.py', 'assert 1 == 1\n')
        self.commit()
        self.assertFalse(self.data('--snapshot', '--path', 'tests')['closable'])
        self.assertEqual(len(self.data(*args)['closable']), 1)
        self.write('tests/test_a.py', 'assert (1, 2)\n')
        self.commit()
        self.write('tests/test_a.py', 'assert value\n')
        diff = self.data('--worktree', '--test-path', 'tests')
        self.assertEqual(diff['test_checks']['diagnostics'], 0)
        self.assertEqual(diff['test_checks']['changes'], 1)

    def test_b6_deletion_and_config_only(self):
        self.write('src/quota.py', 'n=1\nm=2\n')
        self.write('tests/test_del.py', 'def test_del():\n    assert True\n')
        self.commit()
        self.write('src/quota.py', 'm=2\n')
        (self.repo/'tests/test_del.py').unlink()
        result = self.data('--worktree', '--path', 'src', '--test-path', 'tests',
                           '--coverage-json', 'missing.json', '--python-root', '.')
        self.assertEqual(result['coverage']['python']['line']['status'], 'na')
        self.assertEqual(result['test_checks']['changes'], 1)
        self.assertEqual(result['items'][0]['side'], 'before')
        self.write('pom.xml', '<excludes/>')
        self.cli('project', '--test-config', 'pom.xml', '--auto', 'on', '--write')
        command = ['--worktree', '--after-edit', 'auto', '--path', 'src/quota.py']
        self.assertNotIn('test_checks', self.data(*command))
        self.assertEqual(self.data(*command, '--test-config', 'pom.xml')['test_checks']['changes'], 1)
        self.cli(*command, '--test-config', 'another.xml', status=2)

    def test_b6_bad_report_retains_static_diagnostics(self):
        self.write('src/quota.py', 'print(defined)\n')
        plain = self.data('--worktree', '--path', 'src')
        args = ['--worktree', '--path', 'src', '--coverage-json', 'report.json', '--python-root', 'src',
                '--confirm-coverage']
        self.write('report.json', '{"meta":{"format":3},"files":{}}')
        result = self.data(*args, status=1)
        self.assertEqual([i['kind'] for i in result['items'] if i['rule'] == 'F821'],
                         [i['kind'] for i in plain['items'] if i['rule'] == 'F821'])
        self.assertEqual(result['coverage']['python']['line']['status'], 'unknown')

    def test_review_b6_production_move(self):
        self.write('tests/old.py', 'n=1\n'*5)
        self.commit()
        self.write('src/quota.py', 'n=1\n'*5)
        (self.repo/'tests/old.py').unlink()
        args = self.python_report()
        self.cli('project', *args[2:-1], '--test-path', 'tests', '--write')
        command = ['--worktree', '--confirm-coverage']
        measured = self.data(*command)['coverage']['python']
        self.assertEqual(measured['line']['total'], 5)
        self.assertEqual(self.data(*command, '--no-test-checks')['coverage']['python'], measured)

    def test_review_b6_inconsistent_arcs(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.commit()
        args = self.python_report()
        report = json.loads((self.repo/'report.json').read_text())
        file = report['files']['quota.py']
        file['executed_branches'] = [[3, 4], [3, -1]]
        file['missing_branches'] = []
        file['summary'].update(covered_branches=2, missing_branches=0)
        self.write('report.json', json.dumps(report))
        result = self.data('--snapshot', *args, status=1)['coverage']['python']
        self.assertEqual(result['branch']['status'], 'unknown')
        self.assertEqual(result['line']['status'], 'met')

    def test_review_b6_exclusions(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.commit()
        args = self.python_report()
        report = json.loads((self.repo/'report.json').read_text())
        report['files']['quota.py']['summary']['excluded_lines'] = 1
        self.write('report.json', json.dumps(report))
        result = self.data('--snapshot', *args, status=1)['coverage']['python']
        self.assertEqual(result['line']['status'], 'unknown')

    def test_review_b6_java_inconsistent(self):
        self.write('src/A.java', 'class A {}\n')
        self.commit()
        self.write('a.xml', '<report><package name=""><sourcefile name="A.java">'
                   '<line nr="1" mi="1" cb="2"/><counter type="LINE" missed="1" covered="0"/>'
                   '<counter type="BRANCH" missed="0" covered="2"/></sourcefile></package></report>')
        result = self.data('--snapshot', '--jacoco', 'a.xml', '--java-root', 'src',
                           '--path', 'src', '--confirm-coverage', status=1)['coverage']['java']
        self.assertEqual(result['branch']['status'], 'unknown')
        self.assertEqual(result['line']['covered'], 0)

    def test_review_b6_test_cpd(self):
        for name in ('A', 'B'):
            self.write('tests/' + name + '.java', 'class ' + name + ' {}\n')
        self.commit()
        args = ['--snapshot', '--test-path', 'tests', '--duplicates']
        rid = self.decide(self.data(*args), *args)
        self.write('tests/B.java', '// unique fixture\nclass B {}\n')
        self.commit()
        self.assertFalse(self.data('--snapshot', '--test-path', 'tests')['closable'])
        result = self.data(*args)
        self.assertEqual(result['closable'], [rid])
        self.cli('decision', 'resolve', rid, *args, '--result', result['result'], '--write')
        self.assertFalse(self.data(*args)['closable'])

    def test_review_b6_partition_change(self):
        self.write('src/A.java', 'class A {}\n')
        self.write('tests/B.java', 'class B {}\n')
        self.commit()
        args = ['--snapshot', '--duplicates']
        rid = self.decide(self.data(*args), *args)
        split = self.data(*args, '--path', '.', '--test-path', 'tests')
        self.assertEqual(split['duplicate_groups'], 0)
        self.assertNotIn(rid, split['closable'])

    def test_review_b6_generated_restrictions(self):
        # A binding saved before scope checks must not block unrelated generated files.
        self.cli('project', '--path', 'src', '--auto', 'on', '--write')
        profile = Path(self.cli('project').strip())
        profile.write_text(json.dumps(dict(json.loads(profile.read_text()), test_path=['tests'])))
        self.write('src/a.py', function('f', 16))
        self.write('tests/test_a.py', 'assert (1, 2)\n')
        result = self.data('--worktree', '--after-edit', 'auto', '--path', 'src/a.py')
        self.assertEqual(result['paths'], ['src/a.py'])
        self.assertEqual([r['rule'] for r in result['items']], ['CC'])
        self.cli('--worktree', '--test-path', 'tests', status=2)

    def test_recheck_b6_module_groups(self):
        for module in ('a', 'b'):
            self.write(module + '/src/pkg/A.java', 'class A {}\n')
        self.commit()
        package = ('<package name="pkg"><sourcefile name="A.java"><line nr="1" ci="1"/>'
                   '<counter type="LINE" missed="0" covered="1"/></sourcefile></package>')
        self.write('agg.xml', '<report><group name="a">' + package.replace('A.java', 'Other.java')
                   + '</group><group name="b">' + package + '</group></report>')
        args = ['--snapshot', '--path', 'a/src', '--jacoco', 'agg.xml', '--java-root', 'a/src',
                '--confirm-coverage']
        result = self.data(*args, status=1)['coverage']['java']
        self.assertEqual(result['line']['status'], 'unknown')
        self.assertIsNone(result['line']['total'])
        self.assertIn('模块', ''.join(result['reasons']))
        self.write('agg.xml', '<report>' + package + '</report>')
        self.assertEqual(self.data(*args)['coverage']['java']['line']['status'], 'met')

    def test_recheck_b6_source_root_move(self):
        self.write('other/quota.py', 'n=1\n'*5)
        self.commit()
        self.git('branch', 'base')
        self.write('src/quota.py', 'n=1\n'*5)
        (self.repo/'other/quota.py').unlink()
        args = self.python_report()
        self.cli('project', *args[2:-1], '--write')
        for mode in (['--worktree'], ['--target', 'base']):
            if '--target' in mode:
                self.commit()
            direct = self.data(*mode, *args)['coverage']['python']
            self.assertEqual(direct['line']['total'], 5)
            bound = self.data(*mode, '--confirm-coverage')['coverage']['python']
            self.assertEqual(bound['line'], direct['line'])
            self.assertEqual(bound['branch'], direct['branch'])

    def test_recheck_b6_scope_conflicts(self):
        self.cli('project', '--path', 'src', '--write')
        profile = Path(self.cli('project').strip())
        before = profile.read_bytes()
        for opts in [('--test-path', 'tests'), ('--test-config', 'pom.xml'),
                     ('--test-path', 'src/unit', '--exclude', 'src/unit'),
                     ('--test-path', 'src/unit', '--test-path', 'tests')]:
            self.cli('project', *opts, '--write', status=2)
            self.assertEqual(profile.read_bytes(), before)
        profile.write_text(json.dumps(dict(json.loads(before), test_path=['tests'])))
        settings = self.cli('--settings')
        for label in ['冲突', 'src', 'tests']:
            self.assertIn(label, settings)
        self.cli('--worktree', status=2)
        self.cli('project', '--path', 'src', '--path', 'tests', '--write')
        self.assertNotIn('冲突', self.cli('--settings'))
        self.cli('--worktree')

    def test_b6_reaudit_java_counters(self):
        self.write('src/A.java', 'class A {}\n')
        self.commit()
        args = ['--snapshot', '--path', 'src', '--jacoco', 'a.xml', '--java-root', 'src', '--confirm-coverage']
        xml = ('<report><package name=""><sourcefile name="A.java"><line nr="1" ci="1" cb="2"/>'
               '<counter type="LINE" covered="1" missed="0"/>'
               '<counter type="INSTRUCTION" covered="1" missed="0"/>'
               '<counter type="BRANCH" covered="2" missed="0"/></sourcefile></package></report>')
        self.write('a.xml', xml)
        self.assertEqual(self.data(*args)['coverage']['java']['branch']['status'], 'met')
        for key, replacement, expected in [('ci="1"', 'ci="2"', 'unknown'),
                                            ('cb="2"', 'cb="?"', 'met'),
                                            ('covered="2"', 'covered="-1"', 'met')]:
            with self.subTest(key=key):
                self.write('a.xml', xml.replace(key, replacement))
                result = self.data(*args, status=1)['coverage']['java']
                self.assertEqual(result['line']['status'], expected)
                self.assertEqual(result['branch']['status'], 'unknown')

    def test_b6_reaudit_report_drift(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('src/A.java', 'class A {}\n')
        self.commit()
        args = self.python_report()
        self.write('a.xml', '<report><package name=""><sourcefile name="A.java"><line nr="1" mi="1"/>'
                   '<counter type="LINE" covered="0" missed="1"/></sourcefile></package></report>')
        self.tool.write_text(self.tool.read_text().replace('args=sys.argv[1:]', """
report = Path(__file__).parent/'repo'/'report.json'
report.write_bytes(report.read_bytes() + b' ')
args=sys.argv[1:]"""))
        data = self.data('--snapshot', *args, '--jacoco', 'a.xml', '--java-root', 'src', status=1)
        result = data['coverage']['python']
        self.assertEqual(result['line']['status'], 'unknown')
        self.assertFalse(result['confirmed'])
        self.assertIn('变化', ''.join(result['reasons']))
        self.assertEqual(data['coverage']['java']['line']['status'], 'below')
        self.assertEqual([i['path'] for i in data['items'] if i['rule'] == 'COVERAGE'], ['src/A.java'])

    def test_b6_reaudit_saved_paths(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.commit()
        self.cli('project', *self.python_report()[2:-1], '--test-path', 'tests', '--write')
        profile = Path(self.cli('project').strip())
        before = profile.read_bytes()
        for name in ('src', 'src/quota.py', 'A.java'):
            with self.subTest(name=name):
                self.cli('project', '--test-config', name, '--write', status=2)
                self.assertEqual(profile.read_bytes(), before)
        summary = self.cli('--snapshot', '--no-test-checks', '--confirm-coverage')
        self.assertIn('源根 src', summary)
        self.assertIn('排除测试 tests', summary)

    def test_b66_python_import(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('src/generated/a.py', function('ignored', 22))
        self.write('other.py', 'n=1\n')
        self.write('.coveragerc', '[run]\nsource = src\nbranch = true\n[report]\nomit = src/generated/*\n'
                   'fail_under = 97\n[json]\noutput = reports/cov.json\n')
        self.commit()
        self.python_report()
        self.write('reports/cov.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
        args = ['project', '--import-coverage']
        profile = Path(self.cli('project').strip())
        preview = self.cli(*args)
        for label in ('reports/cov.json', 'src/generated', 'fail_under', '97', '90%'):
            self.assertIn(label, preview)
        self.assertFalse(profile.exists())
        self.cli(*args, '--write')
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        data = self.data('--snapshot', '--confirm-coverage')
        result = data['coverage']['python']
        self.assertEqual((result['files'], result['line']['threshold']), (1, 80))
        self.assertTrue(any(r['rule'] == 'CC' for r in data['items']))
        self.write('.coveragerc', '[run]\nsource = src\n')
        self.assertIn('重新导入', self.cli('--worktree', status=1))
        self.write('src/quota.py', 'n=2\n'*5)
        changed = self.data('--worktree', '--confirm-coverage', status=1)['coverage']['python']
        self.assertEqual(changed['line']['status'], 'unknown')
        self.assertIn('重新导入', ''.join(changed['reasons']))
        self.data('--snapshot', '--confirm-coverage')
        self.assertNotIn('coverage', self.data('--worktree', '--no-coverage'))
        self.cli('project', '--coverage-json', '-', '--write')
        self.assertNotIn('.coveragerc', self.cli('--settings'))

    def test_b66_maven_import(self):
        pom = """<project xmlns="http://maven.apache.org/POM/4.0.0"><build><plugins><plugin>
        <groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId><executions>
        <execution><goals><goal>report</goal></goals><configuration>
        <outputDirectory>${project.build.directory}/custom</outputDirectory>
        <excludes><exclude>dto/**</exclude></excludes></configuration></execution>
        <execution><goals><goal>check</goal></goals><configuration><rules><rule><element>BUNDLE</element>
        <limits><limit><counter>LINE</counter><minimum>0.85</minimum></limit>
        <limit><counter>BRANCH</counter><minimum>75%</minimum></limit>
        <limit><counter>INSTRUCTION</counter><minimum>0.99</minimum></limit></limits></rule></rules>
        </configuration></execution></executions></plugin></plugins></build></project>"""
        self.write('app/pom.xml', pom)
        self.write('app/src/main/java/A.java', 'class A {}\n')
        self.write('app/src/main/java/dto/B.java', 'class B {}\n')
        self.commit()
        self.write('app/target/custom/jacoco.xml', '<report><package name=""><sourcefile name="A.java">'
                   '<line nr="1" ci="1"/><counter type="LINE" covered="1" missed="0"/>'
                   '</sourcefile></package></report>')
        args = ['project', '--import-coverage', 'app/pom.xml']
        preview = self.cli(*args)
        for label in ('85%', '75%', 'INSTRUCTION', 'app/target/custom/jacoco.xml', 'app/src/main/java/dto'):
            self.assertIn(label, preview)
        self.cli(*args, '--write')
        result = self.data('--snapshot', '--confirm-coverage', '--min-line', '10')['coverage']['java']
        self.assertEqual((result['files'], result['line']['threshold'], result['branch']['threshold']), (1, 85, 75))
        self.assertEqual(self.data('--worktree')['coverage']['java']['line']['threshold'], 90)
        self.cli('project', '--jacoco', 'custom.xml', '--java-root', 'app', '--write')
        self.assertNotIn('pom.xml', self.cli('--settings'))

    def test_b66_import_safety(self):
        self.write('build.gradle.kts', 'error("never run")')
        args = ['project', '--import-coverage']
        self.cli(*args, '--write', status=2)
        self.write('build/reports/jacoco/test/jacocoTestReport.xml', '<report/>')
        self.assertIn('Gradle', self.cli(*args, '--write'))
        profile = Path(self.cli('project').strip())
        before = profile.read_bytes()
        for name, content in [('pom.xml', '<!DOCTYPE project><project/>'),
                              ('setup.cfg', '[coverage:json]\noutput = ../outside.json'),
                              ('tox.ini', '[coverage:json]\noutput = $HOME/result.json')]:
            self.write(name, content)
            self.cli(*args, name, '--write', status=2)
            self.assertEqual(profile.read_bytes(), before)
        (self.repo/'.coveragerc').symlink_to(self.root/'scanner')
        self.cli(*args, '.coveragerc', '--write', status=2)
        self.cli(*args, '../pom.xml', '--write', status=2)
        self.assertEqual(profile.read_bytes(), before)

    def test_b66_ini_threshold_and_override(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('setup.cfg', '[metadata]\nname = example\n')
        self.write('tox.ini', '[coverage:run]\nsource = src\n[coverage:report]\nfail_under = 87\n'
                   '[coverage:json]\noutput = report.json\n')
        self.commit()
        self.cli('project', '--import-coverage', '--write')
        for branches, expected in [(False, 87), (True, 80)]:
            self.python_report(branches)
            self.write('report.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
            args = ['--snapshot', '--confirm-coverage']
            data = self.data(*args, status=0 if branches else 1)
            self.assertEqual(data['coverage']['python']['line']['threshold'], expected)
            self.assertEqual(self.data(*args, '--min-line', '95', status=0 if branches else 1)
                             ['coverage']['python']['line']['threshold'], 95)
        self.assertNotIn('coverage', self.data('--snapshot', '--no-personal'))
        self.assertNotIn('coverage', self.data('--snapshot', '--path', 'src'))
        self.assertNotIn('coverage', self.data('--worktree', '--test-path', 'tests'))

    @unittest.skipIf(sys.version_info < (3, 11), 'TOML import requires Python 3.11+')
    def test_b66_toml_and_concurrent_drift(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('pyproject.toml', '[tool.coverage.run]\nsource = ["src"]\nbranch = true\n'
                   '[tool.coverage.json]\noutput = "report.json"\n')
        self.commit()
        self.python_report()
        self.write('report.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
        self.write('src/quota.py', 'n=3\n'*5)
        self.cli('project', '--import-coverage', '--write')
        args = ['--worktree', '--confirm-coverage']
        self.assertEqual(self.data(*args)['coverage']['python']['line']['total'], 5)
        self.tool.write_text(self.tool.read_text().replace('args=sys.argv[1:]', """
(Path(__file__).parent/'repo'/'pyproject.toml').write_text('[tool.coverage.run]')
args=sys.argv[1:]"""))
        data = self.data(*args, status=1)
        self.assertFalse(data['coverage']['python']['confirmed'])
        self.assertFalse(any(i['rule'] == 'COVERAGE' for i in data['items']))
        self.assertIn('重新导入', str(data['coverage']))

    def test_branch_review_edit_scope(self):
        self.cli('project', '--auto', 'on', '--coverage-json', 'report.json', '--python-root', '.', '--write')
        self.write('src/x.py', function('f', 12))
        code = """
import os, sys, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from complexity import options, report, project
from complexity_edit import capture

def rejected(args):
    with patch('complexity.collect', side_effect=AssertionError('report read sources')), \\
         patch('complexity_edit.collect', side_effect=AssertionError('capture read sources')):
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

    def test_branch_review_maven_check_scope(self):
        rules = ('<rules><rule><limits><limit><counter>LINE</counter><minimum>0.95</minimum>'
                 '</limit></limits></rule></rules>')
        filters = '<excludes><exclude>dto/**</exclude></excludes>'
        other = '<haltOnFailure>true</haltOnFailure>'
        for plugin, local, expected in [(filters, rules, 80), (rules, filters, 80), (rules, other, 95),
                                        (other, rules, 95), (rules, rules, 80), (rules, '<skip>true</skip>', 80)]:
            with self.subTest(plugin=plugin, local=local):
                self.write('pom.xml', f"""<project><build><plugins><plugin>
                <groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId>
                <configuration>{plugin}</configuration><executions><execution><goals><goal>check</goal></goals>
                <configuration>{local}</configuration></execution></executions></plugin></plugins></build></project>""")
                preview = self.cli('project', '--import-coverage', '--write')
                self.assertIn(f'min_line {expected}%', preview)
                profile = json.loads(Path(self.cli('project').strip()).read_text())
                limits = profile['coverage_imports']['jacoco']['limits']
                self.assertEqual(limits, {'min_line': 95} if expected == 95 else {})
