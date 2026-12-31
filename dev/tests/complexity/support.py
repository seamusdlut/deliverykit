"""Offline B2–B6 fixtures. Tools return synthetic observations, never parse project code."""

import json
import shutil
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[3]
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


class ScannerCase(unittest.TestCase):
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

    def decide(self, data, *scan, index=0, state='accepted', status=0, extra=()):
        return self.cli('decision', 'set', data['items'][index]['id'], *scan,
                        '--result', data['result'], '--write', '--state', state, '--reason',
                        '已核实测试边界', *extra, status=status).split()[0]

    def count_tools(self):
        self.tool.write_text(self.tool.read_text().replace('args=sys.argv[1:]', """
with Path(__file__).with_name('calls').open('a') as log:
    print(sys.argv[1], file=log)
args=sys.argv[1:]"""))
        return self.root / 'calls'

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
