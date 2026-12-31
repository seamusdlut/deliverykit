import json
from pathlib import Path
from tests.complexity.support import ScannerCase, function


class ComplexityCoverageReviewTests(ScannerCase):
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
