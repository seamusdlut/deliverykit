import os
from pathlib import Path
import sys
from unittest.mock import patch
from tests.complexity.support import ScannerCase, KIT, function, STUB


class ComplexityScanTests(ScannerCase):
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
            from lib.complexity import scope as complexity_scope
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
