import json
import re
from tests.complexity.support import ScannerCase


class ComplexityCoverageTests(ScannerCase):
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
