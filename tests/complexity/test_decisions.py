import json
import re
import sys
from tests.complexity.support import ScannerCase, KIT, function


class ComplexityDecisionsTests(ScannerCase):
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
            from lib.validation import digest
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
