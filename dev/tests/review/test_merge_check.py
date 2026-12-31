import json
from pathlib import Path
import subprocess
import sys

from tests.support import KitCase, ROOT


class MergeCheckTests(KitCase):
    def setUp(self):
        super().setUp()
        self.git = self.review_repo()

    def options(self):
        return ['--target', 'base', '--expect-head', self.oid('HEAD'),
                '--expect-target', self.oid('base'), '--run', sys.executable, '-B']

    def oid(self, ref):
        return self.git('rev-parse', ref).decode().strip()

    def save(self, name, text):
        (self.project/name).write_text(text)
        self.git('add', '.')
        self.git('commit', '-m', name)

    def test_clean_merge_breaks_new_caller(self):
        self.git('checkout', 'base')
        self.save('api.py', 'def lookup(key): return key\n')
        self.git('branch', '-f', 'topic')
        self.save('caller.py', 'from api import lookup\nassert lookup(1) == 1\n')
        subprocess.run([sys.executable, '-B', 'caller.py'], cwd=self.project, check=True)
        self.git('checkout', 'topic')
        self.save('api.py', 'def lookup(key, tenant): return key\n')
        subprocess.run([sys.executable, '-B', '-c', 'import api; assert api.lookup(1,2)==1'],
                       cwd=self.project, check=True)
        (self.project/'api.py').write_text('unsaved')
        before = self.git('status', '--porcelain'), self.git('show-ref')
        self.assertEqual(self.scope('compat')['status'], 'clean')
        check = subprocess.run([sys.executable, '-IB', str(ROOT/'tools/review_scope.py'),
                                'merge-check', *self.options(), 'caller.py'],
                               cwd=self.project, capture_output=True)
        self.assertEqual(check.returncode, 1, check.stderr)
        self.assertIn(b"missing 1 required positional argument: 'tenant'", check.stderr)
        result = json.loads(check.stdout)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['exit_code'], 1)
        self.assertNotIn(result['tree'], [self.oid(ref+'^{tree}') for ref in ('HEAD','base')])
        self.assertEqual(before, (self.git('status', '--porcelain'), self.git('show-ref')))
        self.assertEqual((self.project/'api.py').read_text(), 'unsaved')

    def test_ancestor_cleanup_and_stale_input(self):
        self.save('new', 'topic')
        marker = self.base/'cwd'
        command = ['-c', f'import os; assert open("new").read()=="topic"; open({str(marker)!r},"w").write(os.getcwd())']
        opts = self.options()
        result = self.scope('merge-check', *opts, *command)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['tree'], self.oid('HEAD^{tree}'))
        self.assertFalse(Path(marker.read_text()).exists())
        marker.unlink()
        self.save('new', 'advanced')
        self.scope('merge-check', *opts, *command, code=1)
        self.assertFalse(marker.exists())

    def test_conflict_and_unsupported_tree_never_execute(self):
        self.save('a', 'topic')
        self.git('checkout', 'base')
        self.save('a', 'base')
        self.git('checkout', 'topic')
        command = ['-c', 'raise SystemExit(99)']
        self.assertEqual(self.scope('merge-check', *self.options(), *command, code=1)['status'], 'conflict')
        self.git('checkout', 'base')
        (self.project/'link').symlink_to('a')
        self.save('other', 'test')
        self.assertEqual(self.scope('merge-check', *self.options(), *command, code=2)['status'], 'unverified')

    def test_combines_edits_and_distinguishes_missing_tool(self):
        self.save('a', 'topic\nmiddle\nlast\n')
        self.git('checkout', 'base')
        self.save('a', 'first\nmiddle\nbase\n')
        self.git('checkout', 'topic')
        opts = self.options()
        result = self.scope('merge-check', *opts, '-c',
                            'assert open("a").read().splitlines()==["topic","middle","base"]')
        self.assertEqual(result['status'], 'passed')
        missing = self.scope('merge-check', *opts[:-2], str(self.base/'missing'), code=2)
        self.assertEqual(missing['status'], 'unverified')
        self.assertEqual(missing['tree'], result['tree'])
        self.assertNotIn('exit_code', missing)

    def batch(self, plan, code=0):
        return self.scope('merge-check', *self.options()[:-3], '--checks', data=plan, code=code)

    def step(self, name, script='pass', level='L2'):
        return dict(id=name, level=level, argv=[sys.executable, '-B', '-c', script])

    def test_minimum_and_missing(self):
        self.save('README.md', 'docs')
        self.assertEqual(self.scope('compat')['minimum'], 'L1')
        self.git('checkout', 'base')
        self.save('app.py', 'code')
        self.git('checkout', 'topic')
        self.assertEqual(self.scope('compat')['minimum'], 'L2')
        self.assertEqual(self.batch(dict(checks=[]), 2)['missing'], ['L2'])
        self.save('pom.xml', 'dependency')
        self.assertEqual(self.scope('compat')['minimum'], 'L3')
        report = self.batch(dict(checks=[self.step('build')]), 2)
        self.assertEqual(report['missing'], ['L3'])
        self.assertEqual(report['status'], 'unverified')

    def test_shared_checkout_and_revalidation(self):
        self.save('schema.sql', 'schema')
        plan = dict(checks=[self.step('build', 'open("artifact","w").write("ok")'),
                            self.step('test', 'assert open("artifact").read()=="ok"', 'L3')])
        result = self.batch(plan)
        self.assertEqual([c['status'] for c in result['checks']], ['passed','passed'])
        self.assertNotIn('artifact', json.dumps(result))
        def verify(code):
            return self.scope('merge-check','--target','base','--verify-report',
                              data=dict(plan=plan,previous=result),code=code)
        self.assertEqual(verify(0)['freshness'], 'current')
        plan['checks'][1]['argv'][-1] = 'pass'
        self.assertEqual(verify(2)['freshness'], 'stale')
        plan['checks'][1]['argv'][-1] = 'assert open("artifact").read()=="ok"'
        self.git('checkout','base')
        self.save('README.md','new')
        self.git('checkout','topic')
        self.assertEqual(verify(2)['status'], 'unverified')

    def test_failed_and_missing_required_checks(self):
        self.save('app.py','app')
        plan = dict(required=['unit'], checks=[self.step('build')])
        self.assertEqual(self.batch(plan, 2)['missing'], ['unit'])
        plan['checks'] = [self.step('build','raise SystemExit(7)'), self.step('unit')]
        result = self.batch(plan, 1)
        self.assertEqual(result['checks'][0]['exit_code'],7)
        self.assertEqual(result['checks'][1]['status'],'not_run')
        self.assertIn('unit', result['missing'])

    def test_changes_to_tracked_inputs_stop_batch(self):
        self.save('api.py','original')
        plan = dict(checks=[self.step('build','open("api.py","w").write("changed")'),
                            self.step('unit')])
        report = self.batch(plan, 2)
        self.assertEqual(report['checks'][1]['status'], 'not_run')
        self.assertIn('L2', report['missing'])
        self.assertEqual((self.project/'api.py').read_text(),'original')

    def test_plan_validated_before_any_execution(self):
        marker = self.base/'unexpected'
        first = self.step('unit',f'open({str(marker)!r},"w").close()')
        invalid = self.step('unit')
        self.batch(dict(checks=[first,invalid]),1)
        invalid.update(id='other',argv=['relative'])
        self.batch(dict(checks=[first,invalid]),1)
        self.assertFalse(marker.exists())

    def test_docs_only_and_tampered_report(self):
        self.save('guide.md','docs')
        plan = dict(checks=[])
        report = self.batch(plan)
        self.assertEqual(report['required'],['L1'])
        report['checks'].append({'status':'passed'})
        invalid = self.scope('merge-check','--target','base','--verify-report',
                             data=dict(plan=plan,previous=report),code=2)
        self.assertEqual(invalid['freshness'],'stale')

    def test_report_requires_same_review_scope_and_supported_config(self):
        self.save('policy.md', 'extra rules')
        plan = dict(checks=[self.step('unit')])
        previous = self.batch(plan)

        def verify(*extra, code=2):
            return self.scope('merge-check', '--target', 'base', '--verify-report', *extra,
                              data=dict(plan=plan, previous=previous), code=code)

        self.assertEqual(verify(code=0)['freshness'], 'current')
        for extra in [('--rule', 'policy.md'), ('--behavior', 'risk=permissions')]:
            with self.subTest(extra=extra):
                self.assertEqual(verify(*extra)['freshness'], 'stale')
        verify('--rule', 'missing.md', code=1)
        self.git('config', 'merge.custom.driver', 'false')
        self.assertEqual(self.batch(plan, 2)['status'], 'unverified')
        self.assertEqual(verify()['freshness'], 'stale')

    def test_hidden_submodule_cannot_pass_empty_plan(self):
        self.git('update-index', '--add', '--cacheinfo', '160000,' + self.oid('HEAD') + ',libs/core')
        self.git('commit', '-m', 'add gitlink')
        self.git('config', 'diff.ignoreSubmodules', 'all')
        self.assertEqual(self.scope('compat')['minimum'], 'L2')
        result = self.batch(dict(checks=[]), 2)
        self.assertEqual(result['status'], 'unverified')
        self.assertIn('L2', result['missing'])

    def test_documentation_symlink_requires_project_verification(self):
        (self.project/'guide.md').symlink_to('a')
        self.git('add', 'guide.md')
        self.git('commit', '-m', 'link')
        self.assertEqual(self.batch(dict(checks=[]), 2)['status'], 'unverified')
