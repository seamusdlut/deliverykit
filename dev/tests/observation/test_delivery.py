"""Offline delivery evidence tests. No user sessions."""
from unittest import TestCase
from lib.observation.workflow import command_step, Workflow
from lib.observation.activity import Activity


class Delivery(TestCase):
    def test_runner(self):
        for cmd in ['pnpm --filter @example/api run test --runInBand a.spec.ts',
                    'pnpm --filter web test', 'pnpm -r test', 'node --test scripts/*.test.mjs',
                    'pnpm test:scripts', 'pnpm test:targeted api example']:
            self.assertEqual(command_step(cmd)['action'], 'test', cmd)
        for cmd in ['pnpm test --help', 'pnpm test --listTests', 'pnpm test --version',
                    'echo pnpm test', 'node --test && false', 'pnpm --filter app build']:
            self.assertNotEqual((command_step(cmd) or {}).get('action'), 'test', cmd)

    def test_argument_error_and_retry(self):
        a, w = Activity(), Workflow()
        args = {'cmd':'pnpm --filter web test --runInBand'}
        for i, ok, out in [(1, False, 'ERROR Unknown option: secret'), (2, True, '')]:
            w.call(i, i, 'shell', args)
            a.call(i, i, 'shell_calls', 'shell', args)
            w.result(i, i, ok, out)
            a.result(i, 'shell_calls', ok, out)
        self.assertEqual(a.retry_reasons, {'arguments':1})
        steps = w.report()['steps']
        self.assertEqual(steps[0]['action'], 'test_invocation_error')
        self.assertEqual(steps[1]['status'], 'ok')
        self.assertNotIn('secret', str(steps))

    def test_fetch_failure_is_not_an_assertion(self):
        w = Workflow()
        for i, out in enumerate(['[ERROR] fetch failed', 'AssertionError: fetch failed']):
            w.call(i, i, 'shell', {'cmd':'pnpm --filter web test'})
            w.result(i, i, False, out)
        self.assertEqual([s['action'] for s in w.report()['steps']], ['test_fetch_error','test'])
        self.assertEqual(command_step('node scripts/run-targeted-tests.mjs --local api a.spec.ts')['action'], 'test')

    def test_queries_and_missing_targets_are_not_runs(self):
        for cmd in ['pnpm test:targeted web --maxWorkers 2', 'vitest list', 'pytest --co', 'python -m pytest --co', 'jest -v',
                    'pnpm run test --list-tests', 'jest --show-config', 'vitest --help',
                    'node scripts/run-targeted-tests.mjs --local', 'pnpm test:targeted api --runInBand']:
            with self.subTest(command=cmd):
                self.assertNotEqual((command_step(cmd) or {}).get('action'), 'test')
        for cmd in ['pytest -v', 'jest --listTests=false', 'pnpm test:targeted web x.spec.ts']:
            self.assertEqual(command_step(cmd)['action'], 'test')

    def test_only_runner_diagnostics_override_test_failures(self):
        from lib.observation.workflow import failure_kind
        for output in ['[ERROR] Unknown option: runInBand','pytest: error: unrecognized arguments: --abc',
                       ' ERROR  Unknown option: runInBand']:
            with self.subTest(output=output):
                self.assertEqual(failure_kind(output), 'arguments')
        self.assertEqual(failure_kind('AssertionError:\n  Unknown option: xyz'), 'assertion')
        self.assertEqual(failure_kind('FAIL x.spec.ts\n  Unknown option: xyz'), 'unknown')

    def test_usage_preamble_and_targeted_usage_marker(self):
        for cmd, output in [
            ('pytest --abc', 'usage: pytest [options] ...\npytest: error: unrecognized arguments: --abc'),
            ('node scripts/run-targeted-tests.mjs --local other x', '[test:targeted] invalid arguments'),
        ]:
            with self.subTest(command=cmd):
                w = Workflow()
                w.call(1, 1, 'shell', {'cmd': cmd})
                w.result(2, 1, False, output)
                self.assertEqual(w.report()['steps'][0]['action'], 'test_invocation_error')

    def test_targeted_pnpm_banner_and_retry(self):
        banner = ('> ravelocal@0.1.0 test:targeted /repo with spaces\n'
                  '> node scripts/run-targeted-tests.mjs "other" "x"\n\n')
        usage = '[test:targeted] 用法: pnpm test:targeted <api|web> <spec>'
        args = {'cmd': 'pnpm test:targeted other x'}
        for newline in ['\n', '\r\n']:
            with self.subTest(newline=newline):
                output = (banner + usage).replace('\n', newline)
                w, a = Workflow(), Activity()
                w.call(1, 1, 'shell', args)
                w.result(2, 1, False, output)
                self.assertEqual(w.report()['steps'][0]['action'], 'test_invocation_error')
                a.call(1, 1, 'shell_calls', 'shell', args)
                a.result(1, 'shell_calls', False, output)
                a.call(3, 2, 'shell_calls', 'shell', args)
                self.assertEqual(a.retry_reasons, {'arguments': 1})

    def test_targeted_marker_in_test_body_is_not_a_usage_error(self):
        banner = '> pkg@1 test:targeted /repo\n> node scripts/run-targeted-tests.mjs api x\n'
        marker = '[test:targeted] 用法: example'
        for prefix in [banner + 'AssertionError:\n', 'FAIL x.spec.ts\n' + banner,
                       banner.replace('run-targeted-tests', 'other'),
                       banner.replace('test:targeted', 'build'), banner + 'FAIL x.spec.ts\n']:
            with self.subTest(prefix=prefix):
                w = Workflow()
                w.call(1, 1, 'shell', {'cmd': 'pnpm test:targeted api x'})
                w.result(2, 1, False, prefix + marker)
                self.assertEqual(w.report()['steps'][0]['action'], 'test')

    def test_runner_diagnostics_take_priority_over_later_assertions(self):
        for cmd,output,expected in [
            ('pytest', 'E       AssertionError: bad', 'assertion_failed'),
            ('mvn test', 'java.lang.AssertionError: bad', 'assertion_failed'),
            ('pnpm test', '[ERROR] fetch failed\nAssertionError: stale', 'fetch_error'),
            ('pnpm test', '[test:targeted] missing target\nAssertionError: stale', 'invocation_error'),
        ]:
            with self.subTest(output=output):
                w = Workflow()
                w.call(1,1,'shell',{'cmd':cmd})
                w.result(2,1,False,output)
                self.assertEqual(w.report()['steps'][0]['test_outcome'],expected)

    def test_jest_diagnostics_and_wrapped_fetch(self):
        banner = '> pkg@1 test:targeted /repo\n> node scripts/run-targeted-tests.mjs api x\n\n'
        for output,expected in [
            (banner+'[ERROR] fetch failed','fetch_error'),
            ('● Unrecognized CLI Parameter:\n\n  Unrecognized option "bad".','invocation_error'),
            ('FAIL a.spec.ts\n  expect(received).toBe(expected)\n  Expected: 1\n  Received: 2','assertion_failed'),
            ('FAIL a.spec.ts\n  Expected: "AssertionError"', 'unknown'),
            ('AssertionError: Cannot find module','assertion_failed'),
            ('FAIL a.spec.ts\n  ● Test suite failed to run\n  Cannot find module','unknown'),
        ]:
            w=Workflow()
            w.call(1,1,'shell',{'cmd':'pnpm test:targeted api x'})
            w.result(2,1,False,output)
            self.assertEqual(w.report()['steps'][0]['test_outcome'],expected,output)
