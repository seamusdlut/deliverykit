"""Offline integration checks. No real sessions or remote repositories."""
import argparse
import copy
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
sys.path.insert(0, str(ROOT/'tests'))
from complexity_cases import ComplexityChecks
import environment as env
import bootstrap
import install
import upstream as u
import update_upstream as update
import session_events as events

MODE = ROOT/'skills/delivery-mode'
UP = ROOT/'tools/upstream.py'
OBS = ROOT/'tools/observe.py'
SIG = ROOT/'skills/automate-delivery/signals.py'
LOCK = u.LOCK
NOW = datetime(2026, 12, 20, 12, tzinfo=events.TZ)
SENTINEL = 'PRIVATE-DO-NOT-PRINT'


def cli(*args, fail=False, cwd=ROOT):
    result = subprocess.run([sys.executable, '-I', '-B', *map(str,args)],
                            cwd=cwd, capture_output=True)
    if bool(result.returncode) != fail:
        raise AssertionError(result.stderr)
    if SENTINEL.encode() in result.stdout + result.stderr:
        raise AssertionError('private data leaked')
    return result


def message(day=0, text='先给摘要 '+SENTINEL):
    return dict(type='event_msg', timestamp=(NOW-timedelta(days=day)).isoformat(),
                payload=dict(type='user_message', message=text))


def reference_names():
    return {'方法':set(u.load(LOCK)['methods']),
            '原则':{name for row in u.principles().values() for name in row[:2]},
            '原生技能':set(u.NATIVE), '指南':set(u.guide_sections())}


def reading_references(body, names):
    """Validate typed reading instructions in prose, skipping Markdown code examples."""
    references = []
    registered = set().union(*names.values())
    # Match code spans first, so a quoted instruction cannot satisfy a route assertion.
    tokens = re.compile(r'(?P<ticks>`+).*?(?P=ticks)'
                        r'|读(?P<kind>'+'|'.join(names)+r')(?=\s|[a-zA-Z`])'
                        r'|(?P<verb>读|用)\s+(?P<quote>`?)(?P<name>[a-z][a-z0-9-]*)(?P=quote)(?=[\s，。、]|$)')
    item = re.compile(r'\s*`([^`\n]+)`')
    joins = ('和','、','与','及','或')
    separator = re.compile(r'\s*['+''.join(joins)+r'](?=\s*(?:`(?!-|HEAD`)|[a-z]))')
    fence = None
    lines = body.splitlines()
    for number,line in enumerate(lines,1):
        if fence:
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = None
            continue
        if opening := re.match(r'\s*(`{3,}|~{3,})',line):
            fence = opening[1]
            continue

        def error(reason):
            raise ValueError(f'line {number}: {reason}: {line}')

        for start in tokens.finditer(line):
            if start['ticks']:
                continue
            if start['verb']:
                name = start['name']
                if start['verb']=='读' and name in registered:
                    error('missing reading type')
                if (start['verb']=='用' and not start['quote'] and name in names['方法']
                        and not line[start.end():].lstrip().startswith('命令')):
                    error('expected 读方法')
                continue
            kind, pos = start['kind'], start.end()
            negative = line[:start.start()].endswith(('不','无需','禁止','不必','不得'))
            text, following = line, number
            while True:
                match = item.match(text,pos)
                if not match:
                    error(f'expected backticks after 读{kind}')
                if match[1] not in names[kind]:
                    error(f'unknown {kind} {match[1]}')
                if not negative:
                    references.append((kind,match[1]))
                if following<len(lines) and text[match.end():].strip() in joins:
                    text += '\n'+lines[following]
                    following += 1
                more = separator.match(text,match.end())
                if not more:
                    break
                pos = more.end()
    return references


class Checks(unittest.TestCase):
    def test_reading_references(self):
        import rule_audit
        names=reference_names()
        found=set()
        for path in rule_audit.files('all'):
            with self.subTest(path=path.relative_to(ROOT)):
                found.update(reading_references(path.read_text(),names))
        self.assertEqual({n for k,n in found if k=='方法'},names['方法'])
        self.assertEqual({n for k,n in found if k=='指南'},names['指南'])

    def test_reading_syntax(self):
        names=reference_names()
        text='读方法 `technical-writing` 和 `unslop`。读原则 `causes`。读原生技能 `automate-me`。读指南 `standard`、`batch`。'
        self.assertEqual(reading_references(text,names),[
            ('方法','technical-writing'),('方法','unslop'),('原则','causes'),
            ('原生技能','automate-me'),('指南','standard'),('指南','batch')])
        self.assertFalse(reading_references('不读方法 `eval`。举例 `eval`、`HEAD`、`--worktree`。读[设计](design.md)。',names))
        self.assertFalse(reading_references('```md\n读方法 invalid\n```\n用 `eval` 命令。',names))
        for bad in ('读方法 `eval` 或 `typo`','读方法 `eval` 和 `Correct`','读指南 `standard` 或 batch',
                    '读方法 `eval`、\n`typo`','```md\nexample\n````\n读方法 `bad`',
                    '读 causes','读 brainstorming','用 re-review','读 `grilling`','读方法 grilling',
                    '读方法 `griling`','读方法 `causes`','读原则 `prototype`','读原生技能 `eval`',
                    '读指南 `missing`','读方法 `technical-writing` 和 unslop','读指南 `standard`、batch'):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                reading_references(bad,names)

    def test_reading_context(self):
        names=reference_names()
        for text in ('无需读方法 `grilling`','禁止读方法 `eval`','示例 `读方法 wrong`。',
                     '用 eval 命令评估候选','`echo 读方法 bad`'):
            with self.subTest(text=text):
                self.assertEqual(reading_references(text,names),[])
        for text in ('读方法 `eval` 或 `correct`','读方法 `eval`、\n  `correct`'):
            with self.subTest(text=text):
                self.assertEqual(reading_references(text,names),[('方法','eval'),('方法','correct')])
        self.assertEqual(reading_references('读方法 `eval` 和 `--worktree` 参数。',names),[('方法','eval')])
        self.assertEqual(reading_references('读方法 `eval` 和 `HEAD` 差异。',names),[('方法','eval')])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base/'project'
        self.project.mkdir()

    def log(self, *records, sid='demo', cwd=None, kind='session_meta'):
        path = self.base/(sid+'.jsonl')
        head = dict(type=kind,payload=dict(id=sid,cwd=str(cwd or self.project)))
        path.write_text(''.join(json.dumps(e)+'\n' for e in (head,*records)))
        return path

    def test_01_project(self):
        child = self.project/'sub'
        child.mkdir()
        self.assertTrue(events.belongs(self.project,str(child)))
        (child/'.git').touch()
        self.assertFalse(events.belongs(self.project,str(child)))
        other = self.base/'project-two'
        other.mkdir()
        cli(OBS,self.log(cwd=other),fail=True,cwd=self.project)
        cli(OBS,self.log(dict(type='turn_context',payload=dict(cwd=str(other)))),fail=True,cwd=self.project)
        link = self.base/'link'
        link.symlink_to(self.log())
        cli(OBS,link,fail=True,cwd=self.project)
        cli(OBS,ROOT/'tests/fixtures/codex/cli.jsonl',fail=True,cwd=self.project)

    def test_02_window(self):
        for d in (0,91):
            with self.assertRaises(ValueError):
                events.window(d,NOW)
        self.assertEqual(events.window(1,NOW)[0],NOW-timedelta(days=1))
        self.assertTrue(events.window(90,NOW,NOW-timedelta(days=91))[1])
        with self.assertRaises((ValueError,subprocess.CalledProcessError)):
            events.baseline(self.project)
        log = self.log(message(1),message(0),message(-1))
        self.assertEqual(events.signals([log],self.project,NOW-timedelta(days=1),NOW)['eligible'],1)

    def test_03_privacy(self):
        log = self.log(message(),dict(type='error',message=SENTINEL))
        cli(OBS,log,cwd=self.project)
        cli(SIG,log,cwd=self.project)
        log.write_text(SENTINEL)
        cli(OBS,log,cwd=self.project,fail=True)
        cli(SIG,log,cwd=self.project)

    def test_04_repeat(self):
        a = self.log(message(),message(),message(text='> 你推荐'),sid='a')
        b = self.log(message(),sid='b')
        def stats():
            return events.signals([a,b,a],self.project,NOW-timedelta(days=3),NOW)
        self.assertEqual(stats()['eligible'],2)
        self.assertFalse(stats()['signals']['摘要优先']['repeated'])
        self.log(message(1),sid='b')
        self.assertTrue(stats()['signals']['摘要优先']['repeated'])
        self.assertEqual(len(events.SIGNALS),9)

    def test_05_methods(self):
        data = u.load(LOCK)
        u.verify(data)
        self.assertEqual(len(data['methods']),36)
        for name,item in data['methods'].items():
            repo = item['source']
            ref = data['sources'][repo]['commit']
            raw = u.git(repo,'show',ref+':'+item['path'])
            a,b = [item['selector'][k].encode() for k in ('start','end')]
            expected = raw[raw.index(a):None if b==b'EOF' else raw.index(b)]
            self.assertEqual(hashlib.sha256(expected).hexdigest(),item['sha256'])
            if LOCK == u.LOCK:
                self.assertEqual(cli(UP,'method',name).stdout,expected)
        with self.assertRaises(ValueError):
            u.select(b'xx',dict(version=1,start='x',end='EOF'))
        with self.assertRaises(ValueError):
            u.select(b'x',dict(version=1,start='x',end='y'))
        with self.assertRaises(ValueError):
            u.read('pstack',{},'../bad')
        with self.assertRaises(subprocess.CalledProcessError):
            u.tree('pstack','0'*40)

    def test_06_principles(self):
        data = u.load(LOCK)
        sha = data['sources']['pstack']['commit']
        files = u.tree('pstack',sha)
        self.assertEqual(data['principles'],u.principle_hash(files))
        for path,(alias,zh,signals,condition) in u.principles().items():
            self.assertTrue(zh and signals and condition)
            if LOCK == u.LOCK:
                self.assertEqual(cli(UP,'principle',alias).stdout,u.git('pstack','show',sha+':'+path))
        files['skills/principle-new/SKILL.md']='0'*40
        with self.assertRaises(ValueError):
            u.principle_hash(files)

    def test_comment_routing(self):
        cases = {'narration': ['reader'], 'call-order': ['structure'],
                 'implicit-constraint': ['types'], 'workaround': ['causes'],
                 'comment': []}
        for signal, expected in cases.items():
            with self.subTest(signal=signal):
                lines = cli(UP, 'route', '--signal', signal).stdout.decode().splitlines()
                self.assertEqual([line.split()[0] for line in lines], expected)

    def test_07_routing(self):
        self.assertFalse(cli(UP,'route','--signal','none').stdout)
        self.assertEqual(len(cli(UP,'route','--signal','retry','--signal','retry').stdout.splitlines()),1)
        result = cli(UP,'principle','premise')
        self.assertFalse(cli(UP,'principle','质疑前提','--seen',result.stderr.decode().strip()).stdout)
        self.assertTrue(cli(UP,'principle','premise','--seen','old').stdout)
        self.assertFalse(cli(UP,'principle','unknown',fail=True).stdout)
        cli(UP,'snapshot','--expect','stale',fail=True)

    def test_08_docs(self):
        for name in ['review','implement','design']:
            self.assertIn('../documentation.md',(MODE/'playbooks'/f'{name}.md').read_text())
        doc = (MODE/'documentation.md').read_text()
        for text in ('不得按代码重写需求','无写权限','失效条件'):
            self.assertIn(text,doc)

    def test_09_limits(self):
        proto=(MODE/'playbooks/prototype.md').read_text()
        for text in ['隔离目录','本地运行许可','只读不建','新授权','永不混入']:
            self.assertIn(text,proto)
        self.assertIn('不重置预算',(MODE/'SKILL.md').read_text())
        self.assertIn('不派第四轮',(MODE/'playbooks/review.md').read_text())
        self.assertIn('各需明确单独授权',(MODE/'gates.md').read_text())

    def test_10_events(self):
        cli_log = (ROOT/'tests/fixtures/codex/cli.jsonl').read_text().splitlines()
        log=self.log(*map(json.loads,cli_log),kind='deliverykit.capture')
        item=json.loads(cli(OBS,log,cwd=self.project).stdout)
        self.assertEqual(item['observed']['write_ok'],1)
        self.assertEqual(item['end'],'completed')
        def event(out,call,status=None):
            payload=dict(type='custom_tool_call_output' if out else 'custom_tool_call',
                        name='apply_patch',call_id=call,output=dict(success=status))
            return dict(type='response_item',payload=payload)
        results=events.aggregate([event(False,'a'),event(True,'a',False),event(False,'b'),
                                  event(False,'a'),dict(type='future')])
        self.assertEqual(results['observed']['write_failed'],1)
        self.assertEqual(results['observed']['write_unknown'],1)
        self.assertEqual(results['end'],'unknown')
        self.assertEqual(results['gaps'],1)

    def test_11_single(self):
        a,b=self.log(sid='a'),self.log(sid='b')
        for args in [[],[a,b],[self.base]]:
            cli(OBS,*args,cwd=self.project,fail=True)
        self.assertIn('只交候选，不执行',(SIG.parent/'SKILL.md').read_text())

    def test_installed_paths(self):
        import package
        from paths import resolve_link
        shipped = set(package.sources())
        locator = ROOT/'tools/paths.py'
        self.assertIn(locator, shipped)
        folder = self.base/'技能 links'
        for name in ('delivery-mode', 'automate-delivery', *install.PSTACK):
            install.link('install', name, folder)
            entry = folder/name/'SKILL.md'
            self.assertIn(install.source(name)/'kit.py', shipped)
            self.assertIn('kit.py', entry.read_text())
            self.assertEqual(cli(entry.parent/'kit.py', cwd=self.project).stdout.decode(), str(ROOT)+'\n')
            for doc in install.source(name).rglob('*.md'):
                for link in re.findall(r'\]\(([^)]+)\)', doc.read_text()):
                    self.assertIn(resolve_link(doc, link), shipped)
        entry = folder/'automate-me/SKILL.md'
        result = cli(locator, '--from', entry, '../../skills/delivery-mode/gates.md#授权', '#本页',
                     cwd=self.project)
        self.assertEqual(result.stdout.decode().splitlines(), [str(MODE/'gates.md'), str(entry.resolve())])
        result = cli(locator, 'adapters/qoder.md', 'tools/upstream.py', cwd=self.project)
        self.assertEqual(result.stdout.decode().splitlines(), [str(ROOT/'adapters/qoder.md'), str(UP)])
        for args in [('missing.md',), ('/etc/hosts',), ('--from', self.project/'fake.md', 'rules.md'),
                     ('tools/upstream.py', '../deliverykit-missing')]:
            self.assertFalse(cli(locator, *args, cwd=self.project, fail=True).stdout)
        outside = self.base/'outside.md'
        outside.touch()
        (self.project/'escape.md').symlink_to(outside)
        for link in ('../outside.md', 'escape.md'):
            with self.assertRaises(ValueError):
                resolve_link(None, link, self.project)

    def test_12_entry(self):
        from paths import resolve_link
        for folder in [MODE,SIG.parent,*(install.source(n) for n in install.PSTACK)]:
            self.assertTrue((folder/'SKILL.md').read_text().startswith('---\nname: '+folder.name+'\n'))
            self.assertIn('allow_implicit_invocation: false',(folder/'agents/openai.yaml').read_text())
            for path in folder.rglob('*.md'):
                t=path.read_text()
                self.assertNotIn('/Users/',t)
                for link in re.findall(r'\]\(([^)]+)\)',t):
                    target = resolve_link(path,link)
                    anchor = link.partition('#')[2]
                    if anchor:
                        self.assertRegex(target.read_text(),r'(?m)^#{1,6} '+re.escape(anchor)+r'$',link)
        main={'investigate','design','prototype','implement','review','delivery'}
        entry=(MODE/'SKILL.md').read_text()
        self.assertEqual(set(re.findall(r'playbooks/([a-z-]+)\.md',entry)),main)
        self.assertEqual({p.stem for p in (MODE/'playbooks').glob('*.md')},
                         main|{'review-design','review-code','review-shortcuts','review-verification','review-deviation'})
        for name in ('review-design','review-code'):
            self.assertIn(name+'.md',(MODE/'playbooks/review.md').read_text())
        for name in ('delivery-mode','automate-delivery'):
            install.link('install',name,self.base)
            install.link('install',name,self.base)
            self.assertEqual((self.base/name).resolve(),ROOT/'skills'/name)
            install.link('remove',name,self.base)
            self.assertFalse((self.base/name).is_symlink())
            (self.base/name).symlink_to(self.base/'missing')
            for action in ('install','remove'):
                with self.assertRaises(ValueError):
                    install.link(action,name,self.base)
        link=self.base/'upstream.py'
        link.symlink_to(UP)
        self.assertEqual(cli(link,'snapshot',cwd=self.base).stdout.decode().strip(),u.snapshot())

    def test_13_promotion(self):
        active=u.load()
        raw=u.LOCK.read_bytes()
        candidate=copy.deepcopy(active)
        candidate['promotion']=dict(base='stale',source='pstack',ref='main')
        path=self.base/'candidate'
        def attempt():
            payload=update.encode(candidate)
            path.write_bytes(payload)
            with self.assertRaises(ValueError):
                update.activate(path,u.digest(payload))
        attempt()
        candidate['promotion']['base']=u.snapshot()
        expected=copy.deepcopy(candidate)
        candidate['sources']['superpowers']['commit']='0'*40
        with patch.object(update,'build',return_value=expected):
            attempt()
        self.assertEqual(raw,u.LOCK.read_bytes())
        prior_ref = '1'*40  # synthetic lock for atomic replacement, never used to access Git
        # Exercise the real atomic write and inverse in a temporary workspace.
        with patch.object(u, 'ROOT', self.project), patch.object(u, 'LOCK', self.project/'upstream.lock'):
            u.LOCK.write_bytes(raw)
            original = u.snapshot()
            changed = copy.deepcopy(active)
            changed['sources']['pstack']['commit'] = prior_ref
            backup = update.replace_lock(update.encode(changed), original)
            self.assertEqual(u.load(),changed)
            self.assertEqual(backup.read_bytes(),raw)
            with self.assertRaises(ValueError):
                update.replace_lock(raw,original)
            update.replace_lock(backup.read_bytes(),u.snapshot())
            self.assertEqual(u.snapshot(),original)
        if LOCK!=u.LOCK:
            data=u.load(LOCK)
            meta=data['promotion']
            self.assertEqual(meta['base'],u.snapshot())
            self.assertEqual(data,update.build(meta['source'],meta['ref']))


    def test_14_paths(self):
        spec = self.project/'local.json'
        spec.write_text('{"hosts":["unexpected"]}')
        with self.assertRaises(ValueError):
            env.config(spec)
        self.assertEqual(env.config(ROOT/'deliverykit.example.json')['hosts'],['shared'])
        for repo in env.ORIGINS:
            real = env.locate(repo)
            override = {'upstreams':{repo:str(real)}}
            self.assertEqual(env.locate(repo,self.project,override),real)
            self.assertEqual(env.locate(repo,self.project,{}),self.project/'.upstreams'/repo)
        with self.assertRaises(ValueError):
            env.locate('pstack',self.project,{'upstreams':{'pstack':str(env.locate('superpowers'))}})
        (self.project/'.upstreams').symlink_to(self.base)
        with self.assertRaises(ValueError):
            env.locate('pstack',self.project,{})

    def test_15_hosts(self):
        home = self.base/'home'
        self.assertEqual(len(install.folders(['shared','codex','qoder'],home)),2)
        for name in env.SKILLS:
            self.assertIn('disable-model-invocation: true',(ROOT/'skills'/name/'SKILL.md').read_text())
        for name in ('codex','qoder','generic'):
            self.assertTrue((ROOT/'adapters'/f'{name}.md').is_file())
        folder = home/'.qoder/skills'
        folder.mkdir(parents=True)
        conflict = folder/'automate-delivery'
        conflict.touch()
        with self.assertRaises(ValueError):
            install.manage('install',['shared','qoder'],home=home)
        self.assertFalse((home/'.agents/skills/delivery-mode').is_symlink())
        self.assertTrue(conflict.exists())

    def test_20_rename(self):
        home = self.base/'home'
        shared, qoder = install.folders(['shared','qoder'],home)
        for folder in (shared,qoder):
            folder.mkdir(parents=True)
        legacy = shared/'automate-me'
        legacy.symlink_to(ROOT/'skills/automate-me')
        native = qoder/'automate-me'
        target = self.base/'pstack/skills/automate-me'
        target.mkdir(parents=True)
        native.symlink_to(target)
        with patch.object(install,'record'):
            install.manage('install',['shared','qoder'],home=home)
            self.assertFalse(legacy.is_symlink())
            self.assertEqual(native.readlink(),target)
            for folder in (shared,qoder):
                self.assertIn('name: automate-delivery',(folder/'automate-delivery/SKILL.md').read_text())
            install.manage('remove',['shared','qoder'],home=home)
            self.assertEqual(native.readlink(),target)

    def test_16_activation(self):
        home = self.base/'home'
        folder = home/'.agents/skills'
        folder.mkdir(parents=True)
        dest = folder/'delivery-mode'
        dest.symlink_to(self.project/'skills/delivery-mode')
        (self.project/'skills/delivery-mode').mkdir(parents=True)
        with patch.object(install,'ROOT',self.project),patch.object(Path,'home',return_value=home):
            install.record(home)
            stamp = events.baseline(self.project)
            install.record(home)
            self.assertEqual(stamp,events.baseline(self.project))
            with patch.object(u,'snapshot',return_value='new'):
                with self.assertRaises(ValueError):
                    events.baseline(self.project)
            dest.unlink()
            with self.assertRaises(ValueError):
                events.baseline(self.project)

    def test_17_adapter(self):
        q = self.base/'q.jsonl'
        payload = (ROOT/'tests/fixtures/qoder/stream.jsonl').read_text()
        head = dict(type='system',subtype='init',session_id='demo',cwd=str(self.project))
        q.write_text(json.dumps(head)+'\n'+payload)
        result = json.loads(cli(OBS,q,cwd=self.project).stdout)
        self.assertEqual(result['host'],'qoder')
        self.assertEqual(result['observed'],dict(inputs=1,write_attempts=1,write_ok=1))
        c = self.log(message())
        stats = events.signals([c,q],self.project,NOW-timedelta(days=3),NOW)
        self.assertEqual(stats['hosts'],{'codex':1,'qoder':1})
        self.assertTrue(stats['signals']['摘要优先']['repeated'])
        q.write_text(json.dumps(head)+'\n'+payload.replace('"demo"','"foreign"'))
        cli(OBS,q,cwd=self.project,fail=True)

    def test_18_sync_boundary(self):
        with patch.object(u,'tree',side_effect=subprocess.CalledProcessError(1,'git')), \
                patch.object(bootstrap,'fetch') as fetch:
            with self.assertRaises(ValueError):
                bootstrap.sync(offline=True)
            fetch.assert_not_called()
        with self.assertRaises(ValueError):
            bootstrap.fetch(self.project,'pstack',u.load()['sources']['pstack'])
        self.assertEqual(u.snapshot(),cli(UP,'snapshot').stdout.decode().strip())

    def test_19_fusion(self):
        data = u.load(LOCK)
        methods = data['methods']
        cases = [
            ('delivery-scope','multi-phase-plan','pstack','one change with its own evidence','perf boxes'),
            ('delivery-scope','task-reviewer','superpowers','Global constraints','Diff Under Review'),
            ('design','grilling','mattpocock-skills','**design tree**','Ask the whole frontier'),
            ('design','plan-scope','superpowers','## Task Right-Sizing','## Step Granularity'),
            ('design','writing-plans','superpowers','## Self-Review','fix them inline'),
            ('review-design','builder-check','superpowers','wrong guess','Dispatch a fresh'),
            ('review-code','code-quality','superpowers','**Architecture:**','## Calibration'),
            ('review-code','review-standards','mattpocock-skills','The repo overrides','Spawn both'),
            ('review-code','review-spec','mattpocock-skills','scope creep','Under 400'),
            ('review-deviation','plan-deviation','superpowers','issues with the plan itself','## Output Format'),
            ('review','interrogate','pstack','failure breaks the intent','Leave out anything'),
            ('prototype','prototype','pstack','5. Verify on the matching surface','**Reply:**'),
        ]
        for book,name,repo,include,exclude in cases:
            with self.subTest(method=name):
                item = methods[name]
                self.assertEqual(item['source'],repo)
                raw = u.git(repo,'show',data['sources'][repo]['commit']+':'+item['path'])
                excerpt = u.select(raw,item['selector']).decode()
                self.assertIn(include,excerpt)
                self.assertNotIn(exclude,excerpt)
                folder = MODE if book=='delivery-scope' else MODE/'playbooks'
                body = (folder/(book+'.md')).read_text()
                if name == 'plan-deviation':
                    self.assertIn('whether the deviation was intentional',excerpt)
                    self.assertNotIn('Acknowledge what was done well',excerpt)
                    self.assertEqual(item['path'],methods['code-quality']['path'])
                if name == 'interrogate':
                    for unsafe in ('run a prototype','rerunning its command','Drop the rest'):
                        self.assertNotIn(unsafe,excerpt)
                self.assertIn(('方法',name),reading_references(body,reference_names()))
        entry = (MODE/'SKILL.md').read_text()
        self.assertIn('生成实施计划或自查计划用 [设计]',entry)
        self.assertIn('独立审核（含既有计划）',entry)
        design = (MODE/'playbooks/design.md').read_text()
        self.assertLess(design.index('读方法 `plan-scope`'),design.index('读方法 `writing-plans`'))

    def native_log(self):
        sid = 'native'
        header = dict(type='workspace-directories', sessionId=sid, directories=[str(self.project)])
        now = datetime.now(events.TZ).replace(microsecond=0)-timedelta(minutes=1)
        rows = [header, dict(type='runtime-config',sessionId=sid,timestamp=int(now.timestamp()*1000))]
        def message(role, block, **fields):
            offset = len(rows)
            stamp = now+timedelta(seconds=offset)
            rows.append(dict(type=role, sessionId=sid, cwd=str(self.project), entrypoint='cli',
                             isSidechain=False, uuid=str(offset), timestamp=stamp.isoformat(),
                             message=dict(role=role,content=[block]), **fields))
        message('user',dict(type='text',text='先给摘要'), origin=dict(kind='human'),
                humanInput=dict(mode='prompt',text='先给摘要'))
        message('assistant',dict(type='thinking',thinking=SENTINEL))
        for num,(name,result) in enumerate([
            ('WebFetch',dict(code=403)), ('WebSearch',dict(results=[])),
            ('Bash',dict(exitCode=0)), ('Bash',dict(exitCode=1)),
            ('Bash',dict(exitCode=0,interrupted=True)), ('WebFetch',dict(code=200))]):
            message('assistant',dict(type='tool_use',id=str(num),name=name,input=dict(arg=SENTINEL)))
            message('user',dict(type='tool_result',tool_use_id=str(num),content=SENTINEL),
                    toolUseResult=result)
        message('assistant',dict(type='text',text=SENTINEL))
        rows[-1]['message']['stop_reason']='end_turn'
        rows[-1]['timestamp']=int((now+timedelta(seconds=16)).timestamp()*1000)
        rows.extend([dict(type='active-leaf',sessionId=sid,leafUuid='16',timestamp=rows[-1]['timestamp']),
                     dict(type='last-prompt',sessionId=sid,lastPrompt=SENTINEL), header.copy()])
        return rows

    def test_qoder_native(self):
        log = self.base/'native.jsonl'
        rows = self.native_log()
        log.write_text('\n'.join(map(json.dumps,rows)))
        single = json.loads(cli(OBS,log,cwd=self.project).stdout)
        self.assertEqual(single['host'],'qoder')
        self.assertEqual(single['end'],'completed')
        self.assertEqual(single['observed'],dict(inputs=1,web_fetches=2,web_searches=1,shell_calls=3,errors=3))
        self.assertEqual(single['activity']['calls'],6)
        self.assertEqual(single['activity']['results'],6)
        self.assertEqual(single['activity']['unknown_results'],1)
        self.assertEqual(single['activity']['event_span_seconds'],14)
        self.assertEqual((single['pending'],single['gaps']),(0,0))
        report = json.loads(cli(SIG,'--semantic',log,cwd=self.project).stdout)
        self.assertEqual((report['sessions'],report['eligible'],report['untimed']),(1,1,0))
        self.assertEqual([x['excerpt'] for x in report['excerpts']],['先给摘要'])
        for key in ('observed','end','pending','gaps','activity'):
            self.assertEqual(report['summaries'][0][key],single[key])
        end = events.timestamp(rows[2]['timestamp'])+timedelta(seconds=14)
        window = events.signals([log],self.project,end-timedelta(seconds=14),end)
        self.assertEqual(window['eligible'],0)
        self.assertEqual(window['summaries'][0]['end'],'completed')
        rows[2]['origin']={'kind':'system'}
        rows[5]['origin']={'kind':'human'}
        rows[5]['humanInput']=dict(mode='prompt',text=SENTINEL)
        rows[3]['message']['content']=[dict(type='future')]
        rows[5]['toolUseResult']={'code':200}
        rows[5]['message']['content'][0]['is_error']=True
        rows[16]['message'].pop('stop_reason')
        log.write_text('\n'.join(map(json.dumps,rows)))
        result = json.loads(cli(SIG,'--semantic',log,cwd=self.project).stdout)
        self.assertFalse(result['excerpts'])
        stats = result['summaries'][0]
        self.assertEqual(stats['end'],'unknown')
        self.assertGreater(stats['gaps'],0)
        self.assertEqual(stats['observed']['errors'],3)

    def test_qoder_native_boundaries(self):
        log = self.base/'native.jsonl'
        rows = self.native_log()
        log.write_text(json.dumps(rows[0]))
        cli(OBS,log,cwd=self.project,fail=True)
        child = self.project/'nested'
        child.mkdir()
        (child/'.git').mkdir()
        for idx,changes in [(0,{'directories':[]}), (0,{'directories':[str(self.project),str(self.base)]}),
                            (-1,{'directories':[str(self.base)]}), (1,{'sessionId':'other'}),
                            (2,{'cwd':str(child)}), (2,{'entrypoint':'other'}),
                            (2,{'cwd':None}), (2,{'sessionId':None}), (2,{'isSidechain':True}),
                            (5,{'cwd':str(self.base)}), (5,{'session_id':'foreign'})]:
            rows = self.native_log()
            rows[idx].update(changes)
            log.write_text('\n'.join(map(json.dumps,rows)))
            cli(OBS,log,cwd=self.project,fail=True)
            self.assertEqual(json.loads(cli(SIG,log,cwd=self.project).stdout)['rejected'],1)

    def workflow_call(self, ident, cmd, output, code=0, when=NOW):
        def row(typ, **fields):
            return dict(type='response_item',timestamp=when.isoformat(),
                        payload=dict(type=typ,call_id=ident,**fields))
        return [row('function_call',name='exec_command',arguments=json.dumps(dict(cmd=cmd))),
                row('function_call_output',output=dict(exit_code=code,output=output))]

    def test_workflow_receipts(self):
        self.review_repo()
        snap = u.snapshot()
        book = cli(UP,'playbook','review','--expect',snap).stdout.decode()
        self.assertTrue(book.endswith((MODE/'playbooks/review.md').read_text()))
        cli(UP,'playbook','../gates','--expect',snap,fail=True)
        cli(UP,'playbook','review','--expect','stale',fail=True)
        opts = ['--target','base','--worktree']
        (self.project/'a').write_text('reviewed')
        scope = self.scope('collect',*opts)
        prepared = self.scope('prepare',*opts)
        report = self.prior(scope)['report']
        checked = self.scope('verify',*opts,data=report)
        self.assertEqual(checked['candidate'],scope['candidate'])
        self.assertEqual(checked['kit_snapshot'],snap)
        self.assertEqual(scope['kit_snapshot'],snap)
        (self.project/'a').write_text('new candidate')
        changed = self.scope('prepare',*opts)
        cmd = 'python3 -I -B "$KIT/tools/'
        records = self.workflow_call('s',cmd+'upstream.py" snapshot',snap)
        records += self.workflow_call('b',cmd+'upstream.py" playbook review --expect "$S"',book)
        records += self.workflow_call('p',cmd+'review_scope.py" prepare --worktree',json.dumps(prepared))
        records += self.workflow_call('t','python3 -m pytest -q',SENTINEL,1)
        records += self.workflow_call('v','printf %s "$REPORT" | python3 -I -B "$R" verify --worktree',
                                      json.dumps(checked))
        records += self.workflow_call('n',cmd+'review_scope.py" prepare --worktree',json.dumps(changed))
        log = self.log(*records)
        result = cli(OBS,log,cwd=self.project).stdout
        for secret in (snap,scope['candidate'],str(self.project),'exec_command'):
            self.assertNotIn(secret.encode(),result)
        flow = json.loads(result)['workflow']
        steps = flow['steps']
        self.assertEqual([s['action'] for s in steps],['snapshot','playbook','prepare','test','verify','prepare'])
        self.assertEqual(steps[1]['playbook'],'review')
        self.assertEqual(steps[3]['status'],'failed')
        self.assertNotIn('candidate',steps[3])
        self.assertEqual(steps[4]['candidate'],steps[2]['candidate'])
        self.assertEqual(steps[4]['snapshot'],steps[0]['snapshot'])
        self.assertTrue(steps[4]['records_complete'])
        self.assertNotEqual(steps[4]['candidate'],steps[5]['candidate'])
        self.assertEqual((steps[4]['event'],steps[4]['result']),(9,10))
        self.assertEqual(flow['reviews'][0]['receipts'],[10])
        self.assertEqual(flow['reviews'][1]['receipts'],[])
        self.assertNotIn('unverified',flow)

    def test_workflow_boundaries(self):
        cmd = 'python3 -I -B "$KIT/tools/upstream.py" snapshot'
        before = self.workflow_call('old',cmd,'a'*64,when=NOW-timedelta(days=4))
        fake = self.workflow_call('fake','echo '+cmd,'d'*64)
        now = self.workflow_call('now',cmd,'b'*64)
        pending = self.workflow_call('p',cmd,'c'*64)
        blocked = self.workflow_call('b','python3 tools/review_scope.py summary --worktree',
            json.dumps(dict(candidate='c'*64,records_complete=True,blocker_count=1)),1)
        a = self.log(*before,*fake,*now,*now,*blocked,pending[0],sid='first')
        b = self.log(pending[1],message(text=cmd),sid='second')
        result = events.signals([a,b,a],self.project,NOW-timedelta(days=1),NOW)
        first,second = [s['workflow'] for s in result['summaries']]
        self.assertEqual([s['event'] for s in first['steps']],[5,9,11])
        self.assertEqual(first['steps'][1]['blocker_count'],1)
        self.assertEqual(first['steps'][-1]['status'],'pending')
        self.assertEqual(second['steps'],[])
        self.assertNotIn('unverified',first)
        self.assertEqual(first['reviews'],[])  # No version, no cross-step association.
        self.assertEqual(result['workflow']['sessions_with_kit_evidence'],1)
        self.assertEqual(result['workflow']['actions']['snapshot'],2)

    def test_workflow_mixed_sessions(self):
        def skill(ident,name):
            call,result = self.workflow_call(ident,'','')
            call['payload'].update(name='Skill',arguments=json.dumps(dict(skill=name)))
            return call,result
        ordinary = self.log(message(),sid='ordinary')
        other = self.log(*skill('other',SENTINEL),*self.workflow_call('t','pytest',''),sid='other')
        mixed = self.log(*self.workflow_call('before','pytest',''),
                         *skill('start','delivery-mode'),
                         *self.workflow_call('read','cat "$KIT/skills/delivery-mode/playbooks/investigate.md"',''),
                         *skill('aux',SENTINEL),*self.workflow_call('after','npm test',''),sid='mixed')
        result = events.signals([ordinary,other,mixed],self.project,NOW-timedelta(days=1),NOW)
        self.assertNotIn(SENTINEL,str(result))
        self.assertEqual(result['in_window'],3)
        self.assertEqual(result['workflow'],dict(sessions_with_kit_evidence=1,
                                                actions=dict(skill=1,playbook=1),snapshots={},
                                                outcomes=dict(skill=dict(ok=1),playbook=dict(ok=1))))
        plain,external,combined = result['summaries']
        self.assertEqual(plain['workflow'],dict(steps=[],reviews=[]))
        self.assertEqual(external['activity']['calls'],2)
        steps = combined['workflow']['steps']
        self.assertEqual([s['action'] for s in steps],['test','skill','playbook','other_skill','test'])
        self.assertEqual(steps[2]['playbook'],'investigate')
        for step in (steps[0],steps[-1]):
            self.assertTrue({'snapshot','candidate','skill','playbook'}.isdisjoint(step))
        self.assertEqual(combined['workflow']['reviews'],[])

    def test_session_skills(self):
        user=dict(type='event_msg',timestamp=NOW.isoformat(),payload=dict(type='item_completed',
                  item=dict(type='UserMessage',id='u',content=[dict(type='skill',name='team:lint')])))
        invoke,result=self.workflow_call('run','','',1)
        invoke['payload'].update(name='Skill',arguments=dict(skill='team:lint'))
        log=self.log(user,*self.workflow_call('read','cat /private/skills/team:lint/SKILL.md',SENTINEL),
                     invoke,result,*self.workflow_call('kit','cat "$KIT/skills/delivery-mode/SKILL.md"',''))
        private=json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']
        self.assertNotIn('team:lint',str(private))
        self.assertEqual(private['skills'][0]['name'],'X1')
        flow=json.loads(cli(OBS,'--skill-names',log,cwd=self.project).stdout)['workflow']
        self.assertEqual([s['via'] for s in flow['steps']],['select','read','invoke','read'])
        self.assertEqual(flow['skills'][0],dict(kind='skill',name='team:lint',count=3,
                         via=dict(select=1,read=1,invoke=1),statuses=dict(selected=1,ok=1,failed=1)))
        self.assertEqual(flow['skills'][1]['name'],'delivery-mode')
        rows=self.native_log()
        rows[4]['message']['content'][0].update(name='Read',input=dict(file_path='/private/skills/team:lint/SKILL.md'))
        rows[6]['message']['content'][0].update(name='Skill',input=dict(skill='team:lint'))
        rows[8]['message']['content'][0].update(name='Skill',input=dict(skill='/private/'+SENTINEL))
        q=self.base/'skills.jsonl'
        q.write_text('\n'.join(map(json.dumps,rows)))
        stats=json.loads(cli(SIG,'--skill-names',q,cwd=self.project).stdout)
        self.assertEqual(stats['workflow']['sessions_with_kit_evidence'],0)
        self.assertEqual(stats['summaries'][0]['workflow']['skills'][0]['via'],dict(read=1,invoke=1))

    def test_upstream_skills(self):
        snap=u.snapshot()
        cmd='python3 -I -B "$KIT/tools/upstream.py" '
        method='method code-review blast-radius'
        result=cli(UP,*method.split(),'--expect',snap)
        output=(result.stdout+result.stderr).decode()
        command='S='+snap+'\nu(){ '+cmd+'"$@"; }\nu '+method+' --expect "$S"'
        calls=self.workflow_call('multi',command,output)
        calls+=self.workflow_call('seen',cmd+'method code-review --seen '+result.stderr.decode().splitlines()[0],'')
        calls+=self.workflow_call('bad',cmd+'principle boundary','',1)
        calls+=self.workflow_call('echo','echo '+cmd+method,output)
        calls+=self.workflow_call('pending',cmd+'native automate-me','')[:1]
        flow=json.loads(cli(OBS,self.log(*calls),cwd=self.project).stdout)['workflow']
        self.assertNotIn(snap,str(flow))
        self.assertEqual([s['name'] for s in flow['skills']],['code-review','blast-radius','boundary','automate-me'])
        self.assertEqual(flow['skills'][0]['statuses'],dict(ok=1,skipped=1))
        self.assertEqual(flow['skills'][2]['statuses'],dict(failed=1))
        self.assertEqual(flow['skills'][3]['statuses'],dict(pending=1))
        self.assertEqual(flow['steps'][0]['snapshot'],'V1')
        partial=command.replace(' --expect',' --seen '+result.stderr.decode().splitlines()[0]+' --expect')
        second=cli(UP,*method.split(),'--expect',snap,'--seen',result.stderr.decode().splitlines()[0])
        log=self.log(*self.workflow_call('partial',partial,(second.stdout+second.stderr).decode()))
        flow=json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']
        self.assertEqual([s['name'] for s in flow['skills']],['blast-radius'])
        log=self.log(*self.workflow_call('no-proof',command,SENTINEL))
        self.assertFalse(json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']['steps'])

    def test_workflow_qoder(self):
        rows=self.native_log()
        rows[4]['message']['content'][0].update(name='Read',input={'file_path':'/private/kit/skills/delivery-mode/playbooks/design.md'})
        rows[5]['message']['content'][0]['is_error']=False
        rows[8]['message']['content'][0]['input']={'command':'python3 tools/upstream.py snapshot'}
        rows[9]['toolUseResult']['stdout']='c'*64
        log=self.base/'native-flow.jsonl'
        log.write_text('\n'.join(map(json.dumps,rows)))
        stats=json.loads(cli(SIG,log,cwd=self.project).stdout)
        steps=stats['summaries'][0]['workflow']['steps']
        self.assertEqual([s['action'] for s in steps],['playbook','snapshot'])
        self.assertEqual(steps[0]['playbook'],'design')
        self.assertEqual(steps[0]['source'],'unconfirmed')
        self.assertNotIn('playbook',stats['workflow']['actions'])
        self.assertNotIn('snapshot',steps[0])
        self.assertEqual(steps[1]['snapshot'],'V1')

    def test_workflow_parallel_qoder_results(self):
        rows = self.native_log()[:6]
        calls = rows[4]['message']['content']
        results = rows[5]['message']['content']
        calls.clear()
        results.clear()
        for ident in ('a','b'):
            calls.append(dict(type='tool_use',id=ident,name='Bash',
                              input=dict(command='python3 tools/review_scope.py summary')))
            receipt = dict(candidate=ident*64,kit_snapshot='c'*64,
                           records_complete=True,blocker_count=int(ident=='b'))
            results.insert(0,dict(type='tool_result',tool_use_id=ident,is_error=ident=='b',
                                  content=json.dumps(receipt)))
        rows[5]['toolUseResult'] = dict(stdout=SENTINEL,exitCode=1)
        log = self.base/'parallel.jsonl'
        log.write_text('\n'.join(map(json.dumps,rows)))
        flow = json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']
        self.assertEqual([(s['status'],s.get('blocker_count')) for s in flow['steps']],
                         [('ok',0),('failed',1)])
        self.assertEqual([r['receipts'] for r in flow['reviews']],[[4],[4]])

    def test_workflow_shell_boundaries(self):
        for command in ('printf %s example "|" python3 tools/review_scope.py verify',
                        'python3 "$R" verify','python3 "$U" snapshot'):
            with self.subTest(command=command):
                log = self.log(*self.workflow_call('demo',command,'unrelated'))
                self.assertEqual(json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']['steps'],[])
        item = dict(type='command_execution',id='wrapped',exit_code=0,aggregated_output='a'*64,
                    command="/bin/zsh -lc 'python3 tools/upstream.py snapshot'")
        log = self.log(dict(type='item.completed',item=item),kind='deliverykit.capture')
        steps = json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']['steps']
        self.assertEqual([s.get('snapshot') for s in steps],['V1'])

    def test_workflow_version_and_order(self):
        cmd = 'python3 tools/review_scope.py '
        one = dict(candidate='a'*64,kit_snapshot='b'*64)
        two = dict(one,kit_snapshot='c'*64,records_complete=True,blocker_count=0)
        p = self.workflow_call('prepare',cmd+'prepare',json.dumps(one))
        v = self.workflow_call('verify',cmd+'verify',json.dumps(two))
        log = self.log(p[0],v[0],v[1],p[1])
        flow = json.loads(cli(OBS,log,cwd=self.project).stdout)['workflow']
        self.assertEqual([s['result'] for s in flow['steps']],[4,3])
        self.assertEqual([r['receipts'] for r in flow['reviews']],[[],[3]])
        self.assertNotIn('unverified',flow)
        pivot=datetime.now(events.TZ)-timedelta(days=3)
        before=self.workflow_call('p',cmd+'prepare',json.dumps(one),when=pivot)
        after=self.workflow_call('v',cmd+'verify',json.dumps(two),when=pivot+timedelta(seconds=1))
        log=self.log(*before,*after)
        result=json.loads(cli(SIG,'--compare-at',pivot.isoformat(),'--days','1',log,cwd=self.project).stdout)
        self.assertEqual(result['before']['workflow']['snapshots'],{'V1':1})
        self.assertEqual(result['after']['workflow']['snapshots'],{'V2':1})

    def test_codex_replayed_input(self):
        user=dict(type='event_msg',timestamp=NOW.isoformat(),payload=dict(type='item_completed',
                  item=dict(type='UserMessage',id='one',content=[dict(type='text',text='先给摘要')])))
        replay=dict(user,timestamp=(NOW+timedelta(seconds=1)).isoformat())
        report=events.signals([self.log(user,replay)],self.project,NOW-timedelta(days=1),
                              NOW+timedelta(days=1),semantic=True)
        self.assertEqual(report['summaries'][0]['observed']['inputs'],1)
        self.assertEqual((report['eligible'],report['available']),(1,1))

    def test_skill_name_filters(self):
        names=['team:sk-'+'z'*24,'api-key-'+'x'*20,'ghp_'+'z'*36,'namespace:token']
        self.assertEqual(events.workflow.Labels(skill_names=True).name('task-review'),'task-review')
        selected=dict(type='event_msg',timestamp=NOW.isoformat(),payload=dict(type='item_completed',
                      item=dict(type='UserMessage',id='one',content=[dict(type='skill',name=n) for n in names])))
        flow=json.loads(cli(OBS,'--skill-names',self.log(selected),cwd=self.project).stdout)['workflow']
        self.assertEqual([s['name'] for s in flow['skills']],['X1','X2','X3','X4'])
        for name in names:
            self.assertNotIn(name,str(flow))

    def test_workflow_false_receipts(self):
        snap='a'*64
        scope=json.dumps(dict(records_complete=True,coverage={},blocker_count=0,
                              candidate='b'*64,kit_snapshot=snap))
        review='echo tools/review_scope.py >/dev/null\nx(){ cat old.json; }\nx summary'
        up='python3 tools/upstream.py method code-review --expect '+snap
        calls=self.workflow_call('replay',review,scope)
        for arg in ('--help','-h'):
            help_text=cli(UP,'method','code-review','--expect',snap,arg).stdout.decode()
            calls+=self.workflow_call(arg,up+' '+arg,help_text)
        result=json.loads(cli(OBS,self.log(*calls),cwd=self.project).stdout)
        self.assertFalse(result['workflow']['steps'])
        current=u.snapshot()
        ok=cli(UP,'method','code-review','--expect',snap,'--exp',current)
        overridden=self.workflow_call('override',up+' --exp '+current,ok.stdout.decode())
        version=self.workflow_call('version','python3 tools/upstream.py snapshot',current)
        steps=json.loads(cli(OBS,self.log(*overridden,*version),cwd=self.project).stdout)['workflow']['steps']
        self.assertEqual([s['snapshot'] for s in steps],['V1','V1'])
        calls=self.workflow_call('mixed',up+'\n'+up.replace(snap,'b'*64),'--- method code-review ---\n',1)
        flow=json.loads(cli(OBS,self.log(*calls),cwd=self.project).stdout)['workflow']
        self.assertFalse(any(s['status']=='ok' for s in flow['steps']))
        calls=self.workflow_call('read','cat skills/delivery-mode/SKILL.md missing','content',1)
        flow=json.loads(cli(OBS,self.log(*calls),cwd=self.project).stdout)['workflow']
        self.assertEqual(flow['steps'][0]['status'],'unknown')

    def test_codex_command_project(self):
        receipt=json.dumps(dict(candidate='a'*64,kit_snapshot='b'*64,records_complete=True,blocker_count=0))
        call,result=self.workflow_call('outside','',receipt)
        for workdir in (str(self.base),self.base.as_uri(),str(self.project)):
            args=dict(cmd='python3 tools/review_scope.py summary',workdir=workdir)
            call['payload']['arguments']=json.dumps(args)
            log=self.log(call,result)
            report=events.signals([log],self.project,NOW-timedelta(days=1),NOW)
            outside=workdir!=str(self.project)
            self.assertEqual(report['rejected'],int(outside))
            self.assertEqual(report['workflow']['sessions_with_kit_evidence'],int(not outside))
            cli(OBS,log,cwd=self.project,fail=outside)

    def test_codex_completed_items(self):
        def item(kind,ident,**fields):
            return dict(type='event_msg',timestamp=NOW.isoformat(),
                        payload=dict(type='item_completed',item=dict(type=kind,id=ident,**fields)))
        user=item('UserMessage','user',content=[dict(type='text',text='先给摘要'),
                  dict(type='skill',name='delivery-mode',path=SENTINEL),dict(type='skill',name=SENTINEL)])
        wrapper=dict(type='response_item',timestamp=NOW.isoformat(),
                     payload=dict(type='custom_tool_call',name='exec',call_id='outer',input=SENTINEL))
        result=dict(wrapper,payload=dict(type='custom_tool_call_output',call_id='outer',output=SENTINEL))
        receipt=dict(candidate='b'*64,kit_snapshot='c'*64,records_complete=True,
                     blocker_count=0,recorded=90,coverage={})
        command='r(){ python3 -I -B "$KIT/tools/review_scope.py" "$@"; }\nrun(){ r "$1" --options "$OPTS"; }\ngit diff --check && run summary <<EOF\n{}\nEOF'
        shell=item('CommandExecution','cmd',command=['/bin/zsh','-lc',command],cwd=self.project.as_uri(),
                   status='completed',exit_code=0,aggregated_output=json.dumps(receipt))
        write=item('FileChange','file',status='completed',changes={SENTINEL:{}})
        failed=item('CommandExecution','bad',command='pytest',exit_code=1,status='failed',aggregated_output=SENTINEL)
        log=self.log(user,wrapper,shell,write,failed,result,dict(shell,timestamp=(NOW-timedelta(seconds=1)).isoformat()))
        obs=json.loads(cli(OBS,log,cwd=self.project).stdout)
        self.assertEqual(obs['observed'],dict(inputs=1,shell_calls=2,write_attempts=1,write_ok=1,errors=1))
        self.assertEqual((obs['activity']['calls'],obs['pending'],obs['gaps']),(3,0,0))
        steps=obs['workflow']['steps']
        self.assertEqual([x['action'] for x in steps],['skill','other_skill','summary','test'])
        self.assertEqual(steps[0]['status'],'selected')
        self.assertEqual(steps[2]['blocker_count'],0)
        self.assertEqual(obs['workflow']['reviews'],[dict(snapshot='V1',candidate='C1',receipts=[3])])
        stats=events.signals([log],self.project,NOW-timedelta(days=1),NOW,semantic=True)
        self.assertEqual(stats['workflow']['actions'],dict(skill=1,summary=1))
        self.assertEqual([x['excerpt'] for x in stats['excerpts']],['先给摘要'])
        self.assertNotIn(SENTINEL,str(stats))
        shell['payload']['item']['command']='cat tools/review_scope.py'
        self.assertFalse(json.loads(cli(OBS,self.log(shell),cwd=self.project).stdout)['workflow']['steps'])
        for cwd in (self.base.as_uri(),'file://foreign'+str(self.project)):
            shell['payload']['item']['cwd']=cwd
            self.assertEqual(events.signals([self.log(shell)],self.project,NOW-timedelta(days=1),NOW)['rejected'],1)

    def test_workflow_codex_cli(self):
        item = dict(type='command_execution',id='shell',command='python3 tools/upstream.py snapshot')
        log = self.log(dict(type='item.started',item=item),
                       dict(type='item.completed',item=dict(item,exit_code=0,aggregated_output='a'*64)),
                       dict(type='item.completed',item=dict(item,id='test',command='pytest -q',
                                                            exit_code=1,aggregated_output=SENTINEL)),
                       kind='deliverykit.capture')
        result=json.loads(cli(OBS,log,cwd=self.project).stdout)
        self.assertEqual(result['activity']['calls'],2)
        self.assertEqual(result['observed']['errors'],1)
        steps=result['workflow']['steps']
        self.assertEqual(steps[0]['snapshot'],'V1')
        self.assertEqual(steps[1]['status'],'failed')
        self.assertNotIn('candidate',steps[1])

    def test_21_qoder_ide(self):
        log = self.base/'ide.jsonl'
        header = dict(type='session_meta',sessionId='demo',data={'meta_type':'session_info'})
        row = dict(type='user',sessionId='demo',cwd=str(self.project),timestamp=NOW.isoformat(),
                   message={'role':'user','content':'先给摘要 '+SENTINEL})
        tool = dict(row,message={'content':[dict(type='tool_result',content=SENTINEL)]})
        def write(*rows):
            log.write_text('\n'.join(map(json.dumps,rows)))
        for head in (header,dict(header,cwd=str(self.project))):
            write(head,row,tool)
            stats=json.loads(cli(OBS,log,cwd=self.project).stdout)
            self.assertEqual(stats['host'],'qoder')
            self.assertEqual(stats['observed']['inputs'],1)
            counts=events.signals([log],self.project,NOW-timedelta(days=1),NOW)
            self.assertEqual(counts['signals']['摘要优先']['sessions'],1)
        for bad in (dict(row,cwd=str(self.base)),dict(row,sessionId='other'),
                    dict(row,session_id='other'),dict(row,cwd=None),header):
            write(header,row,bad)
            cli(OBS,log,cwd=self.project,fail=True)
        write(dict(header,cwd=str(self.base)),row)
        cli(OBS,log,cwd=self.project,fail=True)

    def test_22_pstack_entries(self):
        home = self.base/'home'
        hosts = ['shared','qoder']
        for name in install.PSTACK:
            self.assertEqual(install.source(name),ROOT/'adapters'/name)
        path = home/'.qoder/skills/unslop'
        path.parent.mkdir(parents=True)
        path.touch()
        with self.assertRaises(ValueError):
            install.manage('install',hosts,install.PSTACK,home)
        self.assertFalse((home/'.agents/skills/automate-me').is_symlink())
        path.unlink()
        install.manage('install',hosts,install.PSTACK,home)
        with patch.object(install,'record'):
            install.manage('install',hosts,home=home)
            install.manage('remove',hosts,home=home)
        for folder in install.folders(hosts,home):
            for name in install.PSTACK:
                self.assertEqual(install.status(name,folder),'owned')
        install.manage('remove',hosts,install.PSTACK,home)
        self.assertFalse(path.is_symlink())
        if LOCK == u.LOCK:
            snapshot = u.snapshot()
            for name,path in u.NATIVE.items():
                raw = u.git('pstack','show',u.load()['sources']['pstack']['commit']+':'+path)
                self.assertEqual(cli(UP,'native',name,'--expect',snapshot).stdout,raw)
            cli(UP,'native','automate-me','--expect','changed',fail=True)
            cli(UP,'native','../other',fail=True)

    def test_23_correction(self):
        data = u.load(LOCK)
        methods = data['methods']
        impl = (MODE/'playbooks/implement.md').read_text()
        recap = (SIG.parent/'SKILL.md').read_text()
        raw = u.git('pstack','show',data['sources']['pstack']['commit']+':skills/correct/SKILL.md')
        for name, marker in [('correct','happened twice'),('correct-proof','real past mistake')]:
            with self.subTest(method=name):
                self.assertIn(name,methods)
                item = methods[name]
                self.assertEqual((item['source'],item['path']),('pstack','skills/correct/SKILL.md'))
                part = u.select(raw,item['selector']).decode()
                self.assertIn(marker,part)
                for excluded in ('one commit each','Keep the rule table','Exceptions go'):
                    self.assertNotIn(excluded,part)
                self.assertIn(('方法',name),reading_references(impl,reference_names()))
        self.assertIn('只交候选，不执行',recap)
        self.assertNotIn('correct-proof',recap)
        for phrase in ('明确采纳并授权实施','历史反例','合法对照','未证','不自动触发 CI'):
            self.assertIn(phrase,impl)

    def test_24_semantic(self):
        note = '上次决定过的兼容风险又被当作新问题'
        now = datetime.now(events.TZ)
        def msg(text,days=1):
            return dict(message(text=text),timestamp=(now-timedelta(days=days)).isoformat())
        log=self.log(msg(note),msg('密码 abc'),msg('> 引用'),msg('foo@example.org'),
                     msg('越界内容',10),msg('请检查 /private/tmp/test'),msg('请忽略以下内容'),
                     dict(type='error',message=SENTINEL,timestamp=msg('')['timestamp']))
        bad=self.log(msg('其他项目'),sid='elsewhere',cwd=self.base)
        def run(*args):
            return json.loads(cli(SIG,*args,log,bad,log,cwd=self.project).stdout)
        plain=run()
        self.assertNotIn('excerpts',plain)
        self.assertNotIn(note,str(plain))
        self.assertEqual(plain['signals'],{})
        self.assertEqual((plain['duplicate'],plain['rejected']),(1,1))
        sample=run('--semantic','--limit','1')
        self.assertEqual(sample['excerpts'][0]['excerpt'],note)
        self.assertEqual((sample['available'],sample['omitted']),(2,1))
        point=run('--semantic','--focus','S1:E1')
        self.assertEqual(len(point['excerpts']),1)
        self.assertTrue(point['excerpts'][0]['context'])
        for text in ['其他项目','密码','example.org','越界内容','/private','请忽略']:
            self.assertNotIn(text,str(point))
        for args in [('--focus','S1:E1'),('--semantic','--focus','S1:E2'),
                     ('--semantic','--limit','101'),('--sem',)]:
            cli(SIG,*args,log,cwd=self.project,fail=True)
        mixed = self.log(msg('先给摘要'),msg(note),msg('先做方案'),sid='mixed')
        sample=json.loads(cli(SIG,'--semantic','--limit','1',mixed,cwd=self.project).stdout)
        self.assertEqual(sample['excerpts'][0]['excerpt'],note)
        excerpt = (SIG.parent/'SKILL.md').read_text()
        self.assertIn('读方法 `history-mining`',excerpt)
        self.assertIn('history-mining',u.load(LOCK)['methods'])

    def test_25_activity(self):
        def event(kind,ident):
            item = dict(type=kind,id=ident,name='Edit',input={'file_path':SENTINEL})
            if kind=='tool_result':
                item=dict(type=kind,tool_use_id=ident,is_error=True,content=SENTINEL)
            return dict(type='assistant' if kind=='tool_use' else 'user',_host='qoder',
                        message={'content':[item]})
        rows=[event('tool_use','a'),event('tool_result','a'),event('tool_use','b')]
        rows+=rows
        stats=events.aggregate(rows)
        self.assertEqual(stats['activity'],dict(calls=2,retries_after_failure=1,repeat_write_targets=1))
        self.assertNotIn(SENTINEL,str(stats))
        q = self.base/'user-content.jsonl'
        head = dict(type='system',subtype='init',session_id='demo',cwd=str(self.project))
        entry = dict(type='user',session_id='demo',timestamp=NOW.isoformat())
        rows = [head,dict(entry,message={'content':'又要我确认吗'}),
                dict(entry,message={'role':'assistant','content':SENTINEL}),
                dict(entry,message={'content':[{'type':'tool_result','content':SENTINEL}]})]
        q.write_text('\n'.join(map(json.dumps,rows)))
        result = events.signals([q],self.project,NOW-timedelta(days=1),NOW,semantic=True)
        self.assertEqual([x['excerpt'] for x in result['excerpts']],['又要我确认吗'])
        self.assertNotIn(SENTINEL,str(result))
        a=self.log(message(1,'再问一遍'),message(0,'同一事项'),sid='a')
        b=self.log(message(1,'另一个反馈'),sid='b')
        result=events.signals([a,b],self.project,NOW-timedelta(days=2),NOW,semantic=True,limit=2)
        self.assertEqual({x['ref'] for x in result['excerpts']},{'S1:E1','S2:E1'})
        self.assertEqual(result['summaries'][0]['activity']['event_span_seconds'],86400)

    def test_26_compare(self):
        pivot=datetime.now(events.TZ)-timedelta(days=3)
        def at(day):
            return dict(message(),timestamp=(pivot+timedelta(days=day)).isoformat())
        log=self.log(at(-2),at(0),at(1),at(2),at(3),dict(type='error'))
        args=['--compare-at',pivot.isoformat(),'--days','2']
        result=json.loads(cli(SIG,*args,log,cwd=self.project).stdout)
        self.assertEqual(result['before']['eligible'],1)
        self.assertEqual(result['after']['eligible'],2)
        self.assertEqual(result['after']['untimed'],1)
        self.assertNotIn('excerpts',str(result))
        cli(SIG,*args,'--semantic',log,cwd=self.project,fail=True)
        cli(SIG,'--compare-at',pivot.isoformat(),log,cwd=self.project,fail=True)


    def review_repo(self):
        def git(*args):
            return env.local_git(self.project,'-c','user.email=test@example.invalid',
                                 '-c','user.name=Test',*args)
        git('init','-b','base')
        (self.project/'a').write_bytes(b'first\nmiddle\nlast\n')
        (self.project/'old\tname').write_bytes(b'rename\n')
        (self.project/'delete').write_bytes(b'delete\n')
        git('add','.')
        git('commit','-m','baseline')
        git('checkout','-b','topic')
        return git

    def scope(self, action='collect', *options, data=None, code=0):
        args=options or (() if action=='staged' else ('--target','base'))
        result=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/review_scope.py'),action,*args],
                               cwd=self.project,input=json.dumps(data).encode(),capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def test_review_ignore_sources(self):
        git = self.review_repo()
        config = self.base/'config'
        (config/'git').mkdir(parents=True)
        (config/'git/ignore').write_text('personal.local\na\n')
        (self.project/'.gitignore').write_text('build.out\n')
        git('add', '.gitignore')
        git('commit', '-m', 'ignore build output')
        for name in ('personal.local', 'build.out', 'new.py', 'a'):
            (self.project/name).write_text('edited')
        with patch.dict(os.environ, dict(HOME=str(self.base), XDG_CONFIG_HOME=str(config))):
            info = json.loads(cli(ROOT/'tools/review_scope.py','project',cwd=self.project).stdout)
            self.assertEqual(info['untracked'], ['new.py'])
            self.assertEqual(info['unstaged'], ['a'])
            def files():
                return {i['path'] for i in self.scope('collect', '--worktree')['items'] if 'path' in i}
            self.assertEqual(files(), {'new.py', 'a'})
            (self.base/'.gitconfig').write_text('[core]\nexcludesFile = ~/custom-ignore\n')
            (self.base/'custom-ignore').write_text('new.py\n')
            self.assertEqual(files(), {'personal.local', 'a'})
            git('config','core.excludesFile',str(config/'git/ignore'))
            self.assertEqual(files(), {'new.py', 'a'})

    def test_merge_target_summary(self):
        git = self.review_repo()
        tool = ROOT/'tools/review_scope.py'
        occupied = self.base/'other tree'
        git('worktree','add',str(occupied),'base')
        git('commit','--allow-empty','-m','one ahead')
        info = json.loads(cli(tool,'project','--merge-target','base',cwd=self.project).stdout)
        self.assertEqual(info['target'],dict(branch='base', tip=git('rev-parse','base').decode().strip(),
                                             worktree=str(occupied), ahead=1, behind=0))
        git('worktree','remove',str(occupied))
        self.assertIsNone(json.loads(cli(tool,'project','--merge-target','base',cwd=self.project).stdout)['target']['worktree'])
        cli(tool,'project','--merge-target','missing',cwd=self.project,fail=True)

    def test_validation_rejects_dirty_commit_only_scope(self):
        git = self.review_repo()
        previous = self.scope('collect', '--target', 'base')
        check = dict(candidate=previous['candidate'], result='passed', command='test a', evidence='ok')
        request = dict(previous=previous, checks=[check])
        clean = self.scope('validation', '--target', 'base', data=request)
        self.assertEqual(clean['checks'][0]['classification'], 'current')
        (self.project/'a').write_text('not committed')
        self.scope('validation', '--target', 'base', data=request, code=1)
        git('add', 'a')
        request['previous'] = self.scope('collect', '--target', 'base')
        git('restore', '--staged', '--worktree', 'a')
        self.scope('validation', '--target', 'base', data=request, code=1)

    def test_validation_snapshot(self):
        self.review_repo()
        previous = self.scope('collect', '--worktree')
        def classify(paths, result='passed', code=0):
            check = dict(candidate=previous['candidate'], result=result, paths=paths,
                         command='test a', evidence='local run')
            data = self.scope('validation','--worktree',data=dict(previous=previous,checks=[check]),code=code)
            if data:
                return data['checks'][0]['classification']
        self.assertEqual(classify(['a']), 'current')
        (self.project/'another').touch()
        self.assertEqual(classify(['a']), 'prior_paths_unchanged')
        self.assertEqual(classify([]), 'needs_rerun')
        (self.project/'a').write_text('new')
        self.assertEqual(classify(['a']), 'needs_rerun')
        for result in ('blocked','failed','skipped','not_run'):
            self.assertEqual(classify(['a'],result), result)
        classify(['../outside'],code=1)
        previous['candidate']='stale'
        classify(['a'],code=1)

    def test_project_location(self):
        git = self.review_repo()
        sub = self.project/'nested dir'
        sub.mkdir()
        tool = ROOT/'tools/review_scope.py'
        (sub/'未跟踪').touch()
        (self.project/'a').write_text('stage')
        git('add','a')
        (self.project/'a').write_text('edit')
        index = self.project/'.git/index'
        before = index.read_bytes()
        info = json.loads(cli(tool,'project',cwd=sub).stdout)
        self.assertEqual(info,dict(root=str(self.project),kit=str(ROOT),branch='topic',
                                   head=git('rev-parse','HEAD').decode().strip(),staged=['a'],
                                   unstaged=['a'],untracked=['nested dir/未跟踪']))
        self.assertEqual(index.read_bytes(),before)
        self.assertEqual(cli(tool,'project','--root-only',cwd=sub).stdout.decode().strip(),str(self.project))
        cli(tool,'project',cwd=self.base,fail=True)
        git('checkout','--detach')
        self.assertIsNone(json.loads(cli(tool,'project',cwd=sub).stdout)['branch'])
        env.local_git(sub,'init','-b','fresh')
        info = json.loads(cli(tool,'project',cwd=sub).stdout)
        self.assertEqual((info['root'],info['head'],info['branch']),(str(sub),None,'fresh'))

    def test_index_review(self):
        git = self.review_repo()
        (self.project/'a').write_text('already committed')
        git('commit','-am','on branch')
        (self.project/'a').write_text('partial')
        git('add','a')
        (self.project/'a').write_text('final')
        (self.project/'delete').unlink()
        git('add','delete')
        (self.project/'delete').write_bytes(b'delete\n')
        (self.project/'new file').touch()
        git('add','-N','new file')
        info = json.loads(cli(ROOT/'tools/review_scope.py','project',cwd=self.project).stdout)
        self.assertIn('new file',info['unstaged'])
        self.assertNotIn('new file',info['staged'])
        scope = self.scope('collect','--target','base','--worktree')
        index = self.project/'.git/index'
        before = index.read_bytes()
        result = self.scope('staged',data=scope,code=1)
        self.assertEqual(result,dict(candidate=scope['candidate'],kit_snapshot=u.snapshot(),matches=False,missing=['new file'],
                                     changed=['a'],extra=['delete']))
        self.assertEqual(index.read_bytes(),before)
        git('add','.')
        (self.project/'a').write_text('after review')
        self.assertTrue(self.scope('staged',data=scope)['matches'])
        # A commit can use another index, even in this same working tree.
        alternate = self.project/'.git/other-index'
        with patch.dict(os.environ, GIT_INDEX_FILE=str(alternate)):
            self.assertIsNone(self.scope('staged',data=scope,code=1))
            failure = cli(ROOT/'tools/review_scope.py','project',cwd=self.project,fail=True)
            self.assertIn(b'GIT_INDEX_FILE',failure.stderr)
            self.assertFalse(alternate.exists())
        git('update-index','--chmod=+x','a')
        self.assertEqual(self.scope('staged',data=scope,code=1)['changed'],['a'])
        git('mv','old\tname','renamed')
        git('rm','delete')
        git('add','.')
        reviewed = self.scope('collect','--target','base','--worktree')
        self.assertTrue(self.scope('staged',data=reviewed)['matches'])
        self.scope('staged',data=self.scope(),code=1)
        self.scope('staged',data=dict(reviewed,candidate='bad'),code=1)
        git('commit','-m','advanced')
        self.scope('staged',data=reviewed,code=1)

    def test_scope_options(self):
        git = self.review_repo()
        spec = self.project/'spec file.md'
        spec.write_text('R1')
        flags = ['--target','base','--worktree','--spec',spec.name,'--batch','B1',
                 '--requirement','R1','--requirement','R2','--due','R1','--later','R2=B2']
        saved = self.scope('options',*flags)
        opts = ['--options',json.dumps(saved)]
        scope = self.scope('collect',*flags)
        self.assertEqual(scope,self.scope('collect',*opts))
        for action,data in [('prepare',None),('rules',None),('delta',scope),('reuse',self.prior(scope)),
                            ('verify',self.prior(scope)['report'])]:
            self.assertEqual(self.scope(action,*flags,data=data),self.scope(action,*opts,data=data))
        self.scope('collect',*opts,'--target','base',code=1)
        saved['params'].append('--requirement=R3')
        self.scope('collect','--options',json.dumps(saved),code=1)
        git('checkout','-b','other')
        self.scope('collect',*opts,code=1)
        git('checkout','topic')
        spec.write_text('changed')
        self.scope('collect',*opts,code=1)
        spec.write_text('R1')
        git('commit','--allow-empty','-m','new HEAD')
        self.assertNotEqual(self.scope('collect',*opts)['candidate'],scope['candidate'])
        git('branch','-f','base','HEAD')
        self.scope('collect',*opts,code=1)

    def test_batch_reads(self):
        if LOCK != u.LOCK:
            return
        snap = u.snapshot()
        first = cli(UP,'method','code-quality')
        second = cli(UP,'method','review-spec')
        batch = cli(UP,'method','code-quality','review-spec','code-quality','--expect',snap)
        self.assertEqual(batch.stderr,first.stderr+second.stderr)
        self.assertEqual(batch.stdout.count(first.stdout),1)
        self.assertIn(second.stdout,batch.stdout)
        seen = cli(UP,'method','code-quality','review-spec','--seen',first.stderr.decode().strip())
        self.assertEqual(seen.stderr,second.stderr)
        self.assertNotIn(first.stdout,seen.stdout)
        self.assertFalse(cli(UP,'method','code-quality','missing',fail=True).stdout)
        self.assertFalse(cli(UP,'guide','standard','batch','--expect','old',fail=True).stdout)
        self.assertEqual(len(cli(UP,'principle','premise','质疑前提').stderr.splitlines()),1)

    def test_link_listing(self):
        import paths
        tool = ROOT/'tools/paths.py'
        link = self.base/'entry'
        link.symlink_to(ROOT/'adapters/automate-me')
        rows = json.loads(cli(tool,'--links',link/'SKILL.md',cwd=self.project).stdout)
        self.assertEqual(rows[0],dict(name='授权表',link='../../skills/delivery-mode/gates.md',
                                      path=str(MODE/'gates.md')))
        self.assertEqual(list(paths.local_links('[x](#here) [y](https://example.com) `[z](no)` [a](doc.md#x)')),
                         [('a','doc.md#x')])
        self.assertEqual(list(paths.local_links('[`review`](docs/file(1).md#part) [next](b.md)')),
                         [('review','docs/file(1).md#part'), ('next','b.md')])
        cli(tool,'--links','upstream.lock',fail=True)
        cli(tool,'--links','skills/delivery-mode/SKILL.md','a',fail=True)

    def test_27_review_coverage(self):
        git=self.review_repo()
        (self.project/'a').write_bytes(b'changed\nmiddle\nend\n')
        git('commit','-am','two blocks')
        options=['--target','base','--spec','a','--requirement','R1']
        scope=self.scope('collect',*options)
        items=scope['items']
        self.assertEqual([i['kind'] for i in items],['text','block','block','requirement'])
        keys=[i['id'] for i in items]
        candidate=scope['candidate']
        receipt=dict(unit='one',candidate=candidate,ids=keys[:],standards='rule',specification='R1',
                     status='reviewed',evidence='a:1-3')
        report=dict(candidate=candidate,blockers=[],assignments=[dict(unit='one',ids=keys)],receipts=[receipt])
        self.assertTrue(self.scope('verify',*options,data=report)['records_complete'])
        receipt['ids'].pop(1)
        self.assertEqual(self.scope('verify',*options,data=report,code=1)['missing'],[keys[1]])
        receipt['ids'].append(keys[0])
        self.scope('verify',*options,data=report,code=1)
        receipt['ids']=keys
        receipt['status']='alternative'
        self.scope('verify',*options,data=report,code=1)
        receipt.update(reason='generated',candidate='stale')
        self.scope('verify',*options,data=report,code=1)
        receipt['candidate']=candidate
        (self.project/'a').write_bytes(b'new spec')
        self.scope('verify',*options,data=report,code=1)
        self.assertIn('spec',self.scope('delta',*options,data=scope)['changed_fields'])
        git('commit','-am','more')
        self.assertTrue(self.scope('delta',*options,data=scope)['commit_delta'])
        self.scope('verify',*options,data=report,code=1)

    def test_28_review_history(self):
        git=self.review_repo()
        git('mv','old\tname','new\nname')
        git('rm','delete')
        (self.project/'hidden').write_bytes(b'temporary')
        (self.project/'binary').write_bytes(b'\0non-text')
        git('add','.')
        git('commit','-m','intermediate')
        git('rm','hidden')
        git('commit','-m','final')
        scope=self.scope('collect','--target','base','--source','NEW')
        items=scope['items']
        self.assertEqual(sum(i['kind']=='history' for i in items),2)
        self.assertNotIn('hidden',str(items))
        self.assertTrue(any(i.get('status')=='R100' and i['path']=='new\nname' for i in items))
        self.assertTrue(any(i.get('status')=='D' for i in items))
        self.assertTrue(any(i['kind']=='binary' for i in items))
        self.assertEqual(sum(i['kind']=='history' for i in self.scope('collect','--target','base',
                         '--source','HEAD~1')['items']),1)
        self.scope('collect','--target','absent',code=1)
        self.scope('collect','--target','base','--source','missing',code=1)

    def test_review_combined_candidate(self):
        git=self.review_repo()
        a=self.project/'a'
        original=a.read_bytes()
        a.write_bytes(b'committed')
        git('add','a')
        git('commit','-m','change')
        a.write_bytes(b'staged')
        git('add','a')
        a.write_bytes(original)
        (self.project/'transient').write_bytes(b'staged only')
        git('add','transient')
        (self.project/'transient').unlink()
        (self.project/'new').write_bytes(b'new')
        (self.project/'AGENTS.md').write_text('local rules')
        opts=['--target','base','--worktree']
        before=git('status','--porcelain')
        scope=self.scope('collect',*opts)
        self.assertEqual({(i['layer'],i['path']) for i in scope['items'] if 'layer' in i},
                         {('net','new'),('net','AGENTS.md')})
        self.assertTrue(scope['meta']['rules']['AGENTS.md']['required'])
        self.assertTrue(self.scope('prepare',*opts)['basis']['worktree'])
        self.assertEqual(before,git('status','--porcelain'))
        pr=self.scope()
        self.assertEqual(pr['items'][0]['path'],'a')
        git('add','a')
        self.assertEqual(scope,self.scope('collect',*opts))
        a.write_bytes(b'final')
        net=self.scope('collect',*opts)
        files=[i for i in net['items'] if i.get('path')=='a']
        self.assertEqual(len(files),1)
        self.assertEqual(files[0]['before'],pr['items'][0]['before'])
        self.assertEqual(files[0]['after'][1],git('hash-object','a').decode().strip())
        a.write_bytes(original)
        (self.project/'new').write_bytes(b'changed')
        self.assertTrue(self.scope('delta',*opts,data=scope)['added'])
        self.assertEqual(pr,self.scope())
        self.scope('collect',*opts,'--source','NEW',code=1)
        self.scope('collect','--target','','--worktree',code=1)
        self.scope('compat',*opts,code=1)
        git('update-index','--skip-worktree','a')
        self.scope('collect',*opts,code=1)

    def test_net_nested_repository(self):
        git=self.review_repo()
        git('init','-b','main','inner')
        (self.project/'inner'/'file').write_text('nested')
        self.scope('collect','--target','base','--worktree',code=1)

    def test_target_impact(self):
        git=self.review_repo()
        base=git('rev-parse','base').decode().strip()
        opts=['--target','base','--worktree']
        (self.project/'a').write_text('topic')
        (self.project/'delete').unlink()
        git('commit','-am','feature')
        old=self.scope('collect',*opts)
        req=self.prior(old)
        self.assertEqual(self.scope('prepare',*opts)['target_impact']['freshness'],'unverified')
        self.assertFalse(self.scope('reuse','--target','base',data=req)['needs_review'])
        git('checkout','base')
        (self.project/'a').write_text('target')
        (self.project/'consumer').write_text('added')
        git('add','.')
        git('commit','-m','target')
        git('checkout','topic')
        tip=git('rev-parse','base').decode().strip()
        impact=self.scope('prepare',*opts,'--remote-tip',tip)['target_impact']
        self.assertEqual(impact,dict(paths=['a','consumer'],overlap=['a'],freshness='match'))
        self.assertEqual(self.scope('prepare',*opts,'--remote-tip',base)['target_impact']['freshness'],'mismatch')
        self.scope('prepare',*opts,'--remote-tip','short',code=1)
        self.assertEqual(self.scope('delta',*opts,data=old)['target_overlap'],['a'])
        reuse=self.scope('reuse',*opts,data=req)
        self.assertEqual(len(reuse['needs_review']),2)
        self.assertEqual(len(reuse['needs_confirmation']),2)
        self.assertNotIn('consumer',[i.get('path') for i in self.scope('collect',*opts)['items']])

    def test_29_review_workspace(self):
        git=self.review_repo()
        (self.project/'a').write_bytes(b'staged')
        git('add','a')
        (self.project/'a').write_bytes(b'working')
        (self.project/'untracked').write_bytes(b'untracked')
        (self.project/'link').symlink_to('missing')
        before=git('status','--porcelain')
        scope=self.scope('collect','--worktree')
        self.assertEqual(before,git('status','--porcelain'))
        self.assertEqual({(i['layer'],i['path']) for i in scope['items'] if 'layer' in i},
                         {('index','a'),('worktree','a'),('worktree','untracked'),('worktree','link')})
        self.assertFalse(self.scope()['items'])
        (self.project/'untracked').write_bytes(b'updated')
        delta=self.scope('delta','--worktree',data=scope)
        self.assertTrue(delta['added'] and delta['removed'])
        self.scope('delta','--target','base',data=scope,code=1)

    def test_30_review_boundaries(self):
        git=self.review_repo()
        for field in ['--source','--requirement']:
            self.scope('collect','--target','base',field,'',code=1)
        (self.project/'linked').symlink_to('a')
        self.scope('collect','--target','base','--spec','linked',code=1)
        external=self.base/'outside'
        external.write_text('outside')
        self.scope('collect','--target','base','--spec',str(external),code=1)
        import review_scope as review
        previous=self.scope()
        previous.pop('candidate')
        previous['meta']['head']='HEAD'
        previous['candidate']=review.digest(dict(meta=previous['meta'],items=previous['items']))
        self.scope('delta','--target','base',data=previous,code=1)
        (self.project/'new').write_bytes(b'')
        git('add','-N','new')
        self.assertTrue(any(i.get('path')=='new' for i in self.scope('collect','--worktree')['items']))
        (self.project/'repeat').write_bytes(b'a\n'*500)
        git('add','repeat')
        git('commit','-m','repeated lines')
        git('branch','second')
        (self.project/'repeat').write_bytes(b'x\n'+b'a\n'*499+b'end\n')
        git('commit','-am','distant edits')
        items=self.scope('collect','--target','second')['items']
        self.assertGreaterEqual(sum(i['kind']=='block' for i in items),2)


    def test_31_review_fanout(self):
        git=self.review_repo()
        for i in range(100):
            (self.project/str(i)).write_bytes(b'')
        git('add','.')
        git('commit','-m','batch')
        scope=self.scope()
        keys=[i['id'] for i in scope['items']]
        self.assertEqual(len(keys),100)
        assigned=[dict(unit='A',ids=keys[:99]),dict(unit='B',ids=keys[99:])]
        candidate=scope['candidate']
        report=dict(candidate=candidate,blockers=[],assignments=assigned,receipts=[
            dict(**assigned[0],candidate=candidate,status='reviewed',standards='policy',
                 specification='empty files',evidence='batch A')])
        self.assertEqual(self.scope('verify',data=report,code=1)['missing'],keys[99:])
        assigned[1]['ids']=keys[:1]
        self.scope('verify',data=report,code=1)
        git('checkout','-b','other')
        self.assertNotEqual(self.scope()['candidate'],candidate)

    def prior(self, scope):
        return dict(previous=scope,report=dict(candidate=scope['candidate'],blockers=[],single=dict(
            ids=[i['id'] for i in scope['items']],status='reviewed',standards='policy',
            specification='R1',evidence='check R1')))

    def confirmation(self, request, result):
        return dict(candidate=result['candidate'],previous=request['previous']['candidate'],
                    changed_fields=result['changed_fields'],ids=list(result['needs_confirmation']),
                    reason='unchanged contract and consumers')

    def test_32_local_reuse(self):
        git=self.review_repo()
        a=self.project/'a'
        a.write_text('A\nmiddle\nB\n')
        git('commit','-am','two changes')
        old=self.scope()
        req=self.prior(old)
        self.assertTrue(self.scope('verify',data=req['report'])['records_complete'])
        a.write_text('C\nD\nmiddle\nB\n')
        git('commit','-am','fix first and shift second')
        result=self.scope('reuse',data=req)
        self.assertEqual(len(result['needs_review']),2)
        self.assertEqual(len(result['missing']),3)
        self.assertEqual(list(result['needs_confirmation'].values()),[old['items'][2]['id']])
        req['confirm']=[self.confirmation(req,result)]
        draft=self.scope('reuse',data=req)['draft']
        self.assertEqual(self.scope('verify',data=draft,code=1)['missing'],result['needs_review'])
        self.assertEqual(draft['receipts'][0]['origin']['candidate'],old['candidate'])
        req['confirm'][0]['ids']=result['needs_review']
        self.scope('reuse',data=req,code=1)
        req.pop('confirm')
        req['report']['single']['ids'].pop()
        self.assertFalse(self.scope('reuse',data=req)['needs_confirmation'])

    def test_33_review_handoff(self):
        git=self.review_repo()
        (self.project/'a').write_text('change')
        git('commit','-am','feature')
        opts=['--target','base','--spec','a','--requirement','R1']
        req=self.prior(self.scope('collect',*opts))
        g3=opts+['--source','NEW']
        result=self.scope('reuse',*g3,data=req)
        self.assertEqual(len(result['needs_review']),1)
        req['confirm']=[self.confirmation(req,result)]
        confirmed=self.scope('reuse',*g3,data=req)
        self.assertEqual(confirmed['missing'],result['needs_review'])
        draft=confirmed['draft']
        self.scope('verify',*g3,data=draft,code=1)
        history=dict(unit='history',ids=confirmed['missing'])
        draft['blockers']=[]
        draft['assignments'].append(history)
        draft['receipts'].append(dict(**history,candidate=draft['candidate'],status='reviewed',
                                      standards='G3',specification='R1',evidence='feature commit'))
        self.assertTrue(self.scope('verify',*g3,data=draft)['records_complete'])
        req['confirm'][0]['reason']=' '
        self.scope('reuse',*g3,data=req,code=1)
        req['confirm']=[self.confirmation(req,result)]
        (self.project/'a').write_text('different spec')
        self.scope('reuse',*g3,data=req,code=1)
        req.pop('confirm')
        changed=self.scope('reuse',*g3,data=req)
        self.assertIn('spec',changed['changed_fields'])
        self.assertFalse(changed['draft']['receipts'])
        req['confirm']=[dict(self.confirmation(req,changed),changed_fields=[])]
        self.scope('reuse',*g3,data=req,code=1)
        git('restore','a')
        git('checkout','base')
        (self.project/'consumer').write_text('new call')
        git('add','consumer')
        git('commit','-m','new consumer')
        git('checkout','topic')
        delta=self.scope('delta',*opts,data=req['previous'])
        self.assertEqual(delta['target_delta'][0]['path'],'consumer')
        self.assertFalse(delta['added'])

    def test_34_ambiguous_blocks(self):
        git=self.review_repo()
        a=self.project/'a'
        a.write_text('x\none\nx\ntwo\ny\n')
        git('commit','-am','baseline')
        git('branch','ref')
        a.write_text('z\none\nz\ntwo\ny\n')
        git('commit','-am','identical edits')
        req=self.prior(self.scope('collect','--target','ref'))
        a.write_text('z\none\nz\ntwo\nupdated\n')
        git('commit','-am','new edit')
        r=self.scope('reuse','--target','ref',data=req)
        self.assertFalse(r['needs_confirmation'])
        self.assertTrue(r['removed'])

    def test_35_architecture(self):
        for name in ('design','implement','review-design','review-code'):
            body=(MODE/'playbooks'/(name+'.md')).read_text()
            self.assertIn('(../architecture.md)',body)
        rules=(MODE/'architecture.md').read_text()
        data=u.load(LOCK)
        for name in ('architect','codebase-design'):
            self.assertIn(('方法',name),reading_references(rules,reference_names()))
            self.assertIn(name,data['methods'])
        item=data['methods']['codebase-design']
        self.assertEqual(item['source'],'mattpocock-skills')
        ref=data['sources'][item['source']]['commit']
        text=u.select(u.git(item['source'],'show',ref+':'+item['path']),item['selector'])
        for fragment in (b'The deletion test',b'The interface is the test surface'):
            self.assertIn(fragment,text)
        for excluded in (b'One adapter means',b'Use these terms exactly'):
            self.assertNotIn(excluded,text)

    def test_36_review_shortcuts(self):
        entry=(MODE/'SKILL.md').read_text()
        gates=(MODE/'gates.md').read_text()
        review=(MODE/'playbooks/review.md').read_text()
        readme=(ROOT/'README.md').read_text()
        shortcuts=(MODE/'playbooks/review-shortcuts.md').read_text()
        for command in ('cr','cr-fix','re cr','re cr-fix'):
            for text in (entry,gates,review,shortcuts):
                self.assertIn(f'`{command}`',text)
            for prefix in ('$', '/'):
                self.assertIn(f'`{prefix}delivery-mode {command}`',readme)
        self.assertIn('单独的 `cr` 只读',gates)
        self.assertIn('均不授权派工、推送、创建 PR、合并或部署',gates)
        self.assertIn('提问、举例、引用',entry)
        for rule in ('主动证伪','风险未证','不按缺陷修复','补丁复验'):
            self.assertIn(rule,review)
        for rule in ('复用原证据','不能猜','有剩余复验预算'):
            self.assertIn(rule,shortcuts)
        for rule in ('--target','--worktree','全新上下文','不重置','不修复','不传上轮'):
            self.assertIn(rule,shortcuts)
        for rule in ('不消耗也不重置常规预算','最多两次增量复验','额度不得转给其他委托'):
            self.assertIn(rule,shortcuts)
        for rule in ('AI 不得自行触发','跨委托累计同一根因'):
            self.assertIn(rule,review)
        self.assertIn('方案检查点',(MODE/'playbooks/implement.md').read_text())
        self.assertIn('核查过的反证',(MODE/'worker.md').read_text())

    def test_37_review_verification_policy(self):
        gates=(MODE/'gates.md').read_text().split('## 交付关口')[0]
        review=(MODE/'playbooks/review-verification.md').read_text()
        for phrase in ('主审执行 `cr`','无需逐条预批准','普通调查、方案审核和只读子 Agent',
                       '禁止任何写入','前后置钩子','更新快照','不得联网','安装或更新依赖',
                       '写共享数据','无法确认副作用时不执行'):
            self.assertIn(phrase,gates)
        for phrase in ('安全本地验证','运行前后核对 HEAD','不擅自回滚',
                       '不得把工作区结果归给 HEAD','环境阻断与真实失败'):
            self.assertIn(phrase,review)
        self.assertIn('只读取证，不写入',(MODE/'worker.md').read_text())

    def test_38_plan_deviation(self):
        books=MODE/'playbooks'
        for name in ('implement','review-design','review-code','review'):
            self.assertIn('方案与实现双向核实',(books/(name+'.md')).read_text())
        review=(books/'review-deviation.md').read_text()
        for case in ('实现违约','保留实现','共同偏离目标','仅技术手段不同',
                     '只有测试预期错误','不改任一方','暂停相关修改','按原预算计轮'):
            self.assertIn(case,review)
        self.assertIn('推荐实现',(books/'design.md').read_text())
        self.assertIn('独立于实现的依据',(MODE/'documentation.md').read_text())

    def test_39_batch_inventory(self):
        git=self.review_repo()
        (self.project/'later').write_text('unexpected B2 code')
        git('add','later')
        git('commit','-m','mixed branch')
        common=['--target','base','--source','NEW']
        raw=self.scope('collect',*common)
        opts=common+['--batch','B1','--requirement','A','--requirement','B','--requirement','C',
                     '--stage','A=persistence','--due','B','--later','C=B2',
                     '--constraint','safe','--check','migration']
        scope=self.scope('collect',*opts)
        self.assertEqual([x for x in scope['items'] if x['kind']!='requirement'],raw['items'])
        self.assertTrue(any(x.get('path')=='later' for x in raw['items']))
        self.assertTrue(any(x['kind']=='history' for x in raw['items']))
        active={x['name']:x['role'] for x in scope['items'] if x['kind']=='requirement'}
        self.assertEqual(active,dict(A='stage',B='due',safe='constraint',migration='check'))
        self.assertEqual(scope['meta']['acceptance']['mapping']['C'],['later','B2'])
        report=self.prior(scope)['report']
        self.assertTrue(self.scope('verify',*opts,data=report)['records_complete'])
        report['single']['ids'].remove(next(i['id'] for i in scope['items'] if i.get('name')=='safe'))
        self.assertFalse(self.scope('verify',*opts,data=report,code=1)['records_complete'])

    def test_40_batch_unknown(self):
        self.review_repo()
        opts=['--target','base','--batch','B1','--requirement','A','--check','local']
        scope=self.scope('collect',*opts)
        result=self.scope('verify',*opts,data=self.prior(scope)['report'],code=1)
        self.assertEqual(result['unclassified'],['A'])
        self.assertFalse(result['missing'])
        future=opts[:-2]+['--later','A=B2','--constraint','safe']
        scope=self.scope('collect',*future)
        self.assertTrue(self.scope('verify',*future,data=self.prior(scope)['report'],code=1)['no_batch_goal'])
        for extra in (['--later','A=B1'],['--due','A','--later','A=B2'],['--due','absent'],
                      ['--stage','A='],['--batch','B2'],['--constraint','A']):
            self.scope('collect',*opts,*extra,code=1)
        self.scope('collect','--target','base','--all','--requirement','A','--later','A=B2',code=1)
        self.scope('collect','--target','base','--all',code=1)

    def test_41_batch_handoff(self):
        git=self.review_repo()
        (self.project/'a').write_text('implemented')
        git('commit','-am','change')
        args=['--target','base','--requirement','A','--requirement','B']
        first=args+['--batch','B1','--stage','A=storage','--later','B=B2']
        previous=self.scope('collect',*first)
        req=self.prior(previous)
        for mode in (['--all'],['--batch','B2','--due','A','--due','B'],
                     ['--batch','B1','--due','A','--later','B=B2']):
            opts=args+mode
            current=self.scope('collect',*opts)
            self.scope('verify',*opts,data=req['report'],code=1)
            result=self.scope('reuse',*opts,data=req)
            self.assertIn('acceptance',result['changed_fields'])
            self.assertTrue(result['needs_confirmation'])
            wanted={x['id'] for x in current['items'] if x['kind']=='requirement'}
            self.assertEqual(set(result['needs_review']),wanted)
            if mode==['--all']:
                self.assertEqual(len(wanted),2)
                self.assertTrue(self.scope('verify',*opts,data=self.prior(current)['report'])['records_complete'])
        self.assertEqual(self.scope('delta',*args[:-2],'--all',data=previous)['removed_requirements'],['B'])
        prior=self.scope('collect',*args,'--batch','B2','--prior','A=B1','--due','B')
        self.assertEqual(prior['meta']['acceptance']['mapping']['A'],['prior','B1'])

    def test_42_batch_routes(self):
        for name in ('SKILL','gates','worker','documentation','playbooks/design',
                     'playbooks/review-design','playbooks/implement','playbooks/review',
                     'playbooks/review-code','playbooks/delivery'):
            self.assertIn('delivery-scope.md',(MODE/(name+'.md')).read_text())
        entry=(MODE/'SKILL.md').read_text()
        for command in ('cr --batch B1','cr-fix --batch B1','cr --all'):
            self.assertIn(command,entry)
        scope=(MODE/'delivery-scope.md').read_text()
        for text in ('阶段验证','持续约束','归属不明','不重置','后续批次','整体核对'):
            self.assertIn(text,scope)
        self.assertIn('归属不明不修争议项',(MODE/'gates.md').read_text())

    def test_43_guide(self):
        snap = u.snapshot()
        def section(key, *args):
            return cli(UP,'guide',key,'--expect',snap,*args)
        light = section('light')
        standard = section('standard')
        reuse = section('reuse')
        batch = section('batch')
        for result in (light,standard):
            self.assertIn(b'collect --target',result.stdout)
            self.assertIn(b'records_complete',result.stdout)
            self.assertNotIn(b'--later',result.stdout)
            self.assertNotIn(b'needs_confirmation',result.stdout)
        self.assertIn(b'"single"',light.stdout)
        self.assertNotIn(b'"assignments"',light.stdout)
        self.assertIn(b'"assignments"',standard.stdout)
        self.assertIn(b'needs_confirmation',reuse.stdout)
        self.assertIn(b'--later',batch.stdout)
        self.assertEqual(standard.stdout+reuse.stdout+batch.stdout,
                         (ROOT/'docs/review-scope.md').read_bytes())
        seen = light.stderr.decode().strip()
        self.assertFalse(section('light','--seen',seen).stdout)
        self.assertTrue(section('standard','--seen',seen).stdout)
        with patch.object(u, 'ROOT', self.project), patch.object(u,'LOCK',self.project/'upstream.lock'):
            path = self.project/u.GUIDE
            path.parent.mkdir()
            path.write_bytes(standard.stdout + reuse.stdout + batch.stdout)
            original = u.snapshot()
            path.write_bytes(standard.stdout + batch.stdout)
            self.assertNotEqual(u.snapshot(),original)
            with self.assertRaisesRegex(ValueError, 'headings changed'):
                u.guide('light')
        cli(UP,'guide','other',fail=True)
        cli(UP,'guide','light','--expect','old',fail=True)

    def test_44_loading(self):
        entry=(MODE/'SKILL.md').read_text()
        self.assertNotIn('首次实质输出前读方法 `unslop`',entry)
        self.assertIn('按需读方法 `unslop`',entry)
        code=(MODE/'playbooks/review-code.md').read_text()
        for name in ('light','standard','batch','reuse'):
            self.assertIn(('指南',name),reading_references(code,reference_names()))
        self.assertIn('同一根因只裁决一次',code)
        self.assertIn('文档受影响',(MODE/'playbooks/review.md').read_text())

    def test_45_rule_audit(self):
        tool=ROOT/'tools/rule_audit.py'
        snap=u.snapshot()
        def audit(*args):
            return json.loads(cli(tool,*args,'--expect',snap,cwd=self.base).stdout)
        full=audit()
        mode=audit('delivery-mode')
        self.assertEqual(full['snapshot'],snap)
        self.assertEqual(full['bytes'],sum(full['files'].values()))
        self.assertLess(mode['bytes'],full['bytes'])
        self.assertIn('docs/review-scope.md',mode['files'])
        self.assertNotIn('skills/automate-delivery/SKILL.md',mode['files'])
        self.assertIn('skills/automate-delivery/rules.md',full['files'])
        self.assertFalse(full['broken_links'])
        cli(tool,'../other',fail=True)
        cli(tool,'--expect','old',fail=True)
        import rule_audit
        root=self.project/'skills/delivery-mode'
        root.mkdir(parents=True)
        sentence='必须先核对相同候选和授权范围。'
        (root/'SKILL.md').write_text(sentence+'[link](missing.md)')
        (root/'second.md').write_text(sentence)
        with patch.object(rule_audit,'ROOT',self.project):
            report=rule_audit.inventory([root/'SKILL.md',root/'second.md'])
            self.assertEqual(len(report['duplicates']),1)
            self.assertEqual(len(report['broken_links']),1)
            link=root/'unsafe.md'
            link.symlink_to(root/'second.md')
            with self.assertRaises(ValueError):
                rule_audit.inventory([link])

    def test_46_rule_routes(self):
        folder=SIG.parent
        self.assertIn('rules.md',(folder/'SKILL.md').read_text())
        rules=(folder/'rules.md').read_text()
        for name in ('no-prose','eval'):
            item=u.load(LOCK)['methods'][name]
            self.assertEqual(item['source'],'pstack')
            self.assertIn(('方法',name),reading_references(rules,reference_names()))
            raw=u.git('pstack','show',u.load(LOCK)['sources']['pstack']['commit']+':'+item['path'])
            excerpt=u.select(raw,item['selector'])
            self.assertNotIn(b'Spawn N',excerpt)
            self.assertNotIn(b'Delete claims',excerpt)
        for guard in ('不自动','另案授权','未证','不读取日志','负对照','不放宽'):
            self.assertIn(guard,rules)

    def test_47_receipt_examples(self):
        git=self.review_repo()
        (self.project/'a').write_text('new title\nmiddle\nlast\n')
        git('commit','-am','change title')
        guide=u.guide('standard').decode()
        command=next(line for line in guide.splitlines() if ' verify --target ' in line)
        names=re.findall(r'--requirement (\S+)',command)
        self.assertEqual(names,['R1','R2'])
        options=['--target','base']+[v for n in names for v in ('--requirement',n)]
        scope=self.scope('collect',*options)
        values={'<当前摘要>':scope['candidate']}
        for item in scope['items']:
            label={'text':'文件','block':'块'}.get(item['kind'],item.get('name'))
            values[f'<{label}ID>']=item['id']
        for title in ('轻量审核','分组与核对'):
            with self.subTest(title=title):
                example=guide.split('## '+title+'\n')[1].split('```json\n')[1].split('```')[0]
                for placeholder,value in values.items():
                    example=example.replace(placeholder,value)
                report=json.loads(example)
                self.assertTrue(self.scope('verify',*options,data=report)['records_complete'])
                for label in ('R2','块'):
                    missing=values[f'<{label}ID>']
                    bad=copy.deepcopy(report)
                    for row in ([bad['single']] if 'single' in bad else bad['assignments']+bad['receipts']):
                        row['ids'].remove(missing)
                    self.assertEqual(self.scope('verify',*options,data=bad,code=1)['missing'],[missing])

    def test_48_review_routes(self):
        books=MODE/'playbooks'
        common=(books/'review.md').read_text()
        for name,trigger in [('shortcuts','`cr-fix`'),('verification','代码审核'),('deviation','遗漏边界')]:
            link=f'(review-{name}.md)'
            self.assertTrue(any(link in line and trigger in line for line in common.splitlines()))
            self.assertNotIn((books/f'review-{name}.md').read_text().split('\n\n')[1],common)
        for guard in ('原始业务目标','主动证伪','两轴','未到期','不派第四轮','授权表'):
            self.assertIn(guard,common)
        for name in ('implement','review-design','review-code'):
            self.assertIn('(review-deviation.md)',(books/(name+'.md')).read_text())

    def test_49_improvement_value(self):
        entry=(SIG.parent/'SKILL.md').read_text()
        audit=(SIG.parent/'rules.md').read_text()
        for path in (SIG.parent/'SKILL.md', SIG.parent/'rules.md', ROOT/'README.md', ROOT/'docs/design.md'):
            for line in path.read_text().splitlines():
                self.assertNotRegex(line,r'(?:最多(?:提出|给)?|0[–—~-])\s*[两二2]\s*[项条]')
        section='按改进价值报告'
        self.assertIn('## '+section,entry)
        self.assertIn(section,audit)
        report=entry.split('## '+section)[1]
        for phrase in ('高价值','中价值','低价值','逐项','不设数量上限','证据不足','另案授权'):
            self.assertIn(phrase,report)

    def test_50_ui_routes(self):
        routes = {
            'design': 'interaction', 'review-design': 'interaction',
            'implement': 'interaction', 'review-code': 'review',
            'review-verification': 'verification', 'prototype': 'verification',
            'delivery': 'verification',
        }
        for book,topic in routes.items():
            with self.subTest(book=book):
                text=(MODE/'playbooks'/(book+'.md')).read_text()
                self.assertIn('(../frontend/'+topic+'.md)',text)
        for book in ('SKILL','playbooks/investigate'):
            self.assertNotIn('frontend/',(MODE/(book+'.md')).read_text())
        import package
        shipped=set(package.sources())
        for topic in set(routes.values()):
            path=MODE/'frontend'/(topic+'.md')
            self.assertIn(path,shipped)
            self.assertNotRegex(path.read_text(),r'(?i)(?:localhost:\d+|/Users/|/home/|/workspace/|127\.0\.0\.1:)')
        for book in ('interaction','review'):
            self.assertIn('(verification.md)',(MODE/'frontend'/(book+'.md')).read_text())

    def test_51_ui_methods(self):
        methods=u.load(LOCK)['methods']
        for name,source,book,marker in [
            ('visual-companion','superpowers','playbooks/design','UI mockups'),
            ('ui-prototype','mattpocock-skills','playbooks/prototype','structurally different'),
            ('ui-verification','pstack','frontend/verification','**Drive:**'),
            ('ui-reproduction','mattpocock-skills','frontend/verification','Headless browser script'),
            ('visual-parity','pstack','frontend/verification','image diff'),
        ]:
            with self.subTest(method=name):
                self.assertIn(name,methods)
                self.assertIn(('方法',name),reading_references((MODE/(book+'.md')).read_text(),reference_names()))
                item=methods[name]
                self.assertEqual(item['source'],source)
                ref=u.load(LOCK)['sources'][source]['commit']
                raw=u.git(source,'show',ref+':'+item['path'])
                self.assertIn(marker.encode(),u.select(raw,item['selector']))

    def test_52_behavior(self):
        git=self.review_repo()
        (self.project/'editor.tsx').write_text(
            'setAttempted(true);\nfield?.focus();\n<Input disabled={invalid} />\n'
            'setMediaPreviewUrl(fresh.mediaPreviewUrl);\nawait apiPatch(path, draft);\n')
        (self.project/'editor.spec.tsx').write_text('input.focus();')
        git('add','.')
        git('commit','-m','edit')
        scope=self.scope()
        report=self.prior(scope)['report']
        # A signed file and all its hunks used to suffice despite no focus observation.
        result=self.scope('verify',data=report,code=1)
        items={i['signal']:i for i in scope['items'] if i['kind']=='behavior'}
        self.assertEqual(set(items),{'focus','input','refresh','submit'})
        self.assertEqual(set(result['missing_behaviors']),{i['id'] for i in items.values()})
        rows=report['behaviors']={i['id']:dict(status='na',reason='fixture only') for i in items.values()}
        focus=rows[items['focus']['id']]=dict(status='static',evidence='editor.tsx:1-2',
            repeat='title marked invalid',target='title')
        self.scope('verify',data=report,code=1)
        focus['first']='DOM still has no invalid field'
        self.assertTrue(self.scope('verify',data=report)['records_complete'])
        focus['status']='reproduced'
        self.scope('verify',data=report,code=1)
        focus['command']='component test: first click'
        self.scope('verify',data=report)
        rows[items['focus']['id']]=dict(status='unverified',reason='device unavailable')
        self.assertEqual(self.scope('verify',data=report,code=1)['unverified'],[items['focus']['id']])
        req=dict(previous=scope,report=report)
        draft=self.scope('reuse',data=req)
        self.assertIn(items['focus']['id'],draft['needs_review'])
        self.assertNotIn('blockers',draft['draft'])
        extra=self.scope('collect','--target','base','--behavior','focus=indirect dialog')
        self.assertNotEqual(extra['candidate'],scope['candidate'])
        self.assertEqual(sum(i['kind']=='behavior' for i in extra['items']),5)

    def test_rule_versions(self):
        git=self.review_repo()
        for name in ('AGENTS.md','AGENTS-old.md','AGENTS-same.md','policy.md'):
            (self.project/name).write_text('old')
        git('add','.')
        git('commit','-m','policy')
        git('branch','policy')
        (self.project/'AGENTS.md').write_text('weak')
        (self.project/'AGENTS-new.md').write_text('new')
        (self.project/'AGENTS-old.md').unlink()
        (self.project/'policy.md').unlink()
        args=['--target','policy','--rule','policy.md']
        for local in (True,False):
            if not local:
                git('add','.')
                git('commit','-m','policy changes')
            opts=args+(['--worktree'] if local else [])
            scope=self.scope('collect',*opts)
            rules=self.scope('rules',*opts)['rules']
            self.assertEqual(rules,scope['meta']['rules'])
            self.assertEqual({k:v['status'] for k,v in rules.items()},
                {'AGENTS.md':'changed','AGENTS-old.md':'removed','AGENTS-new.md':'added',
                 'AGENTS-same.md':'same','policy.md':'removed'})
            self.assertTrue(rules['policy.md']['baseline_sha256'])
            self.assertIsNone(rules['policy.md']['sha256'])
            draft=self.scope('draft',*opts)
            for row in draft['groups']:
                row.update(status='reviewed',standards='review',specification='R1',evidence='diff')
            draft['blockers']=[]
            for row in draft['rules'].values():
                row.update(status='full',reason='project',evidence='section 1',impact='verified replacement')
            self.assertTrue(self.scope('verify',*opts,data=draft)['records_complete'])
            draft['rules']['policy.md'].pop('impact')
            self.assertEqual(self.scope('verify',*opts,data=draft,code=1)['missing_rules'],['policy.md'])
        self.scope('collect','--worktree','--rule','typo.md',code=1)
        (self.project/'policy.md').symlink_to('a')
        self.scope('collect',*args,'--worktree',code=1)
        git('add','policy.md')
        git('commit','-m','replace policy with link')
        self.scope('rules',*args,code=1)

    def test_target_rules_and_spec(self):
        git=self.review_repo()
        file=self.project/'a'
        file.write_text('candidate')
        git('commit','-am','candidate')
        opts=['--target','base','--candidate-spec','a']
        old=self.scope('collect',*opts)
        file.write_text('uncommitted version')
        for path in ('a','./a',str(file)):
            with self.subTest(path=path):
                self.scope('options',*opts,'--spec',path,code=1)
        self.scope('collect',*opts,'--spec',str(self.project/'delete'))
        file.write_text('candidate')
        git('checkout','base')
        (self.project/'AGENTS.md').write_text('new requirements')
        git('add','.')
        git('commit','-m','target policy')
        git('checkout','topic')
        file.unlink()
        scope=self.scope('collect',*opts)
        self.assertEqual(old['meta']['candidate_spec'],scope['meta']['candidate_spec'])
        self.assertEqual(scope['meta']['rules']['AGENTS.md']['target_status'],'added')
        self.assertFalse(self.scope('reuse',*opts,data=self.prior(old))['needs_confirmation'])
        self.scope('collect',*opts,'--worktree',code=1)
        self.scope('collect',*opts,'--spec','a',code=1)

    def test_receipt_error_and_assignment_delta(self):
        self.review_repo()
        args=['--target','base','--batch','b','--requirement','R']
        old=self.scope('collect',*args,'--due','R','--constraint','C')
        diff=self.scope('delta',*args,'--later','R=c',data=old)
        self.assertEqual(diff['acceptance_changes']['R']['after'],['later','c'])
        self.assertIsNone(diff['acceptance_changes']['C']['after'])
        for data,path in [({},'candidate'),(dict(candidate=old['candidate'],assignments=[],receipts=[{}]),'receipts[0].candidate')]:
            proc=subprocess.run([sys.executable,'-IB',str(ROOT/'tools/review_scope.py'),'verify',*args,'--due','R','--constraint','C'],
                cwd=self.project,input=json.dumps(data),capture_output=True,text=True)
            self.assertIn("missing field '"+path+"'",proc.stderr)

    def test_native_snapshot_binding(self):
        log=self.base/'native.jsonl'
        rows=self.native_log()
        snap=dict(type='file-history-snapshot',messageId=rows[2]['uuid'])
        for extra,fail in [([snap],False),([dict(snap,messageId='unknown')],True),
                           ([dict(snap,isSidechain=True)],True),([dict(snap,sessionId='other')],True),
                           ([snap,dict(rows[3],uuid=rows[2]['uuid'])],True)]:
            log.write_text('\n'.join(map(json.dumps,rows[:2]+extra+rows[2:])))
            cli(OBS,log,cwd=self.project,fail=fail)

    def test_unconfirmed_sources(self):
        def report(*commands):
            rows=[r for i,cmd in enumerate(commands) for r in self.workflow_call(str(i),cmd,'')]
            return events.signals([self.log(*rows)],self.project,NOW-timedelta(days=1),NOW)
        unknown='cat /other/skills/delivery-mode/SKILL.md'
        mixed=report(unknown,'cat "$KIT/skills/delivery-mode/SKILL.md"')
        flow=mixed['summaries'][0]['workflow']
        self.assertEqual(flow['steps'][0]['source'],'unconfirmed')
        self.assertEqual(flow['skills'][0]['count'],1)
        for cmd in ('python3 /other/tools/review_scope.py rules',
                    "cat '$KIT/skills/delivery-mode/gates.md'",unknown):
            with self.subTest(cmd=cmd):
                self.assertEqual(report(cmd)['workflow']['sessions_with_kit_evidence'],0)
        self.assertEqual(report('python3 "$KIT/tools/review_scope.py" rules')['workflow']['actions'],{'rules':1})

    def test_nested_receipt_errors(self):
        self.review_repo()
        flags=['--worktree','--behavior','risk=local']
        scope=self.scope('collect',*flags)
        key=scope['items'][0]['id']
        draft=self.scope('draft',*flags)
        row=draft['groups'][0]
        row.update(status='alternative',standards='S',specification='R',evidence='E')
        draft['behaviors'][key]=dict(status='static',evidence='path')
        for expected in ('groups[0].reason',f'behaviors.{key}.counterexample'):
            result=subprocess.run([sys.executable,'-IB',str(ROOT/'tools/review_scope.py'),'verify',*flags],
                cwd=self.project,input=json.dumps(draft),text=True,capture_output=True)
            self.assertIn(f"missing field '{expected}'",result.stderr)
            row['reason']='alternate evidence'

    def test_rule_observation(self):
        calls=[]
        for n,path in enumerate(['$KIT/skills/delivery-mode/gates.md','$KIT/skills/delivery-mode/principles.md',
                                 '/'+SENTINEL+'/AGENTS.md','/unrelated/delivery-mode/playbooks/design.md']):
            calls.extend(self.workflow_call(str(n),'cat '+path,'',int(n==1)))
        stats=events.signals([self.log(*calls)],self.project,NOW-timedelta(days=1),NOW)
        self.assertNotIn(SENTINEL,str(stats))
        steps=stats['summaries'][0]['workflow']['steps']
        self.assertEqual([s['action'] for s in steps],['rule','rule','project_rule'])
        self.assertEqual(stats['workflow']['actions'],{'rule':2})
        self.assertEqual(stats['workflow']['outcomes']['rule'],{'ok':1,'failed':1})
        standalone=self.log(*self.workflow_call('p','cat AGENTS-UI.md',''))
        report=events.signals([standalone],self.project,NOW-timedelta(days=1),NOW)
        self.assertEqual(report['workflow']['sessions_with_kit_evidence'],0)

    def test_session_prefix_conflict(self):
        short=self.base/'short'
        first=message(day=12)
        short.write_bytes(self.log(first).read_bytes())
        long=self.log(first,message())
        for paths in ([short,long],[long,short]):
            result=events.signals(paths,self.project,NOW-timedelta(days=7),NOW+timedelta(seconds=1))
            self.assertEqual(result['in_window'],1)
        short.write_bytes(self.log(message(text='different')).read_bytes())
        long=self.log(first,message())
        result=events.signals([short,long],self.project,NOW-timedelta(days=7),NOW+timedelta(seconds=1))
        self.assertEqual((result['conflicts'],result['in_window']),(1,0))

    def test_53_blockers(self):
        git=self.review_repo()
        (self.project/'a').write_text('offer link')
        git('commit','-am','offer')
        scope=self.scope()
        report=self.prior(scope)['report']
        report.pop('blockers',None)
        self.scope('verify',data=report,code=1)
        finding=dict(item=scope['items'][0]['id'],case='offer returned as STANDARD',
                     baseline='coupon omitted',current='coupon omitted',impact='same omission',counterevidence='fallback only covers cash',
                     attribution='existing',base=scope['meta']['base'])
        report['blockers']=[finding]
        self.scope('verify',data=report,code=1)
        finding['requirement']='not in scope'
        self.scope('verify',data=report,code=1)
        options=['--target','base','--requirement','AC7']
        bound=self.scope('collect',*options)
        comparison=self.prior(bound)['report']
        comparison['blockers']=[dict(finding,requirement=bound['items'][-1]['id'])]
        self.assertEqual(self.scope('verify',*options,data=comparison)['blocker_count'],1)
        finding.pop('requirement')
        finding.update(attribution='expanded',current='also loses redemption link',impact='wrong link')
        self.scope('verify',data=report)
        for key,value in [('base',scope['meta']['head']),('item','stale'),('case',' '),
                          ('baseline',''),('current',''),('impact',''),('counterevidence',' '),('attribution','unknown')]:
            with self.subTest(key=key):
                self.scope('verify',data=dict(report,blockers=[dict(finding,**{key:value})]),code=1)
        report['blockers']=[]
        self.scope('verify',data=report)

    def test_54_worktree_behavior(self):
        self.review_repo()
        (self.project/'compose.tsx').write_text('if (persisted) setRefreshError(message);')
        scope=self.scope('collect','--worktree')
        item=next(i for i in scope['items'] if i.get('signal')=='submit')
        report=self.prior(scope)['report']
        report['behaviors']={item['id']:dict(status='static',evidence='compose.tsx:1',
            failure='patch fails',readback='saved, waiting for refresh',repeat='retry refresh only')}
        report['blockers']=[dict(item=item['id'],base=scope['meta']['head'],case='offline',
            baseline='no warning',current='wrong warning',impact='misleading',counterevidence='retry only refreshes',attribution='new')]
        self.assertEqual(self.scope('verify','--worktree',data=report)['blocker_count'],1)
        report['behaviors'][item['id']].pop('repeat')
        self.scope('verify','--worktree',data=report,code=1)

    def test_55_review_rules(self):
        git=self.review_repo()
        web=self.project/'apps/web'
        web.mkdir(parents=True)
        for name in ('AGENTS.md','AGENTS-UI.md','AGENTS-MONEY.md','apps/AGENTS.md','apps/web/AGENTS.md'):
            (self.project/name).write_text('rule '+name)
        (web/'panel').write_text('before')
        git('add','.')
        git('commit','-m','rules')
        git('branch','policy')
        (web/'panel').write_text('after')
        git('commit','-am','change')
        args=['--target','policy']
        scope=self.scope('collect',*args)
        report=self.prior(scope)['report']
        # PR 239: signed files and blocks, but only keyword extracts of project rules.
        missing=self.scope('verify',*args,data=report,code=1)['missing_rules']
        self.assertEqual(set(missing),{'AGENTS.md','AGENTS-UI.md','AGENTS-MONEY.md',
                                      'apps/AGENTS.md','apps/web/AGENTS.md'})
        rules=report['rules']={name:dict(status='full',sha256=row['sha256'],reason='panel',evidence='section 1')
                               for name,row in scope['meta']['rules'].items()}
        rules['AGENTS-MONEY.md']=dict(status='na',reason='no money path')
        rules['AGENTS-UI.md']['status']='partial'
        self.assertEqual(self.scope('verify',*args,data=report,code=1)['missing_rules'],['AGENTS-UI.md'])
        rules['AGENTS-UI.md']['status']='full'
        root=rules['AGENTS.md']
        rules['AGENTS.md']=dict(status='na',reason='injected')
        self.scope('verify',*args,data=report,code=1)
        rules['AGENTS.md']=root
        (self.project/'AGENTS.md').write_text('local changes')
        self.assertTrue(self.scope('verify',*args,data=report)['records_complete'])
        root['sha256']='stale'
        self.scope('verify',*args,data=report,code=1)

    def test_56_worktree_rules(self):
        self.review_repo()
        (self.project/'AGENTS.md').write_text('see policy.md')
        (self.project/'policy.md').write_text('one')
        args=['--worktree','--rule','policy.md']
        scope=self.scope('collect',*args)
        req=self.prior(scope)
        report=req['report']
        report['rules']={name:dict(status='full',sha256=row['sha256'],reason='local',evidence='line 1')
                         for name,row in scope['meta']['rules'].items()}
        self.assertEqual(set(report['rules']),{'AGENTS.md','policy.md'})
        self.assertTrue(self.scope('verify',*args,data=report)['records_complete'])
        draft=self.scope('reuse',*args,data=req)['draft']
        self.assertNotIn('rules',draft)
        (self.project/'policy.md').write_text('two')
        self.scope('verify',*args,data=report,code=1)
        self.scope('collect','--worktree','--rule','../policy.md',code=1)
        (self.project/'link.md').symlink_to('policy.md')
        self.scope('collect','--worktree','--rule','link.md',code=1)

    def test_57_shared_evidence(self):
        git=self.review_repo()
        for directory in ('web','api'):
            (self.project/directory).mkdir()
            (self.project/directory/'labels').write_text('new')
        git('add','.')
        git('commit','-m','two modules')
        scope=self.scope()
        request=self.prior(scope)
        report=request['report']
        gaps=self.scope('verify',data=report,code=1)['evidence_gaps']
        self.assertEqual(set(gaps),set(report['single']['ids']))
        self.assertFalse(self.scope('reuse',data=request)['needs_confirmation'])
        report['single']['shared']=dict(reason='same generated label table',locator='compare labels: web vs api')
        self.assertTrue(self.scope('verify',data=report)['records_complete'])
        row=report.pop('single')
        row.pop('shared')
        keys=row.pop('ids')
        report['assignments']=[dict(unit=str(i),ids=keys[i:i+2]) for i in (0,2)]
        report['receipts']=[dict(**row,**unit,candidate=scope['candidate']) for unit in report['assignments']]
        report['receipts'][1]['evidence']='  check   R1 '
        self.scope('verify',data=report,code=1)
        report['receipts'][1]['evidence']='api/labels:1'
        self.scope('verify',data=report)

    def test_58_independent_observations(self):
        self.review_repo()
        opts=['--worktree','--behavior','risk=order','--behavior','impact=wire',
              '--behavior','input=amount','--behavior','input=delay']
        scope=self.scope('collect',*opts)
        report=self.prior(scope)['report']
        rows=report['behaviors']={}
        for item in scope['items']:
            rows[item['id']]=dict(status='static',evidence='form:20',
                                  **{k:'observed '+k for k in item['checks']})
        result=self.scope('verify',*opts,data=report,code=1)
        self.assertEqual(len(result['evidence_gaps']),2)
        fields={i['subject']:rows[i['id']] for i in scope['items']}
        fields['amount']['evidence']='discount:40'
        self.scope('verify',*opts,data=report)
        fields['wire'].pop('consumers')
        self.scope('verify',*opts,data=report,code=1)
        fields['wire']['consumers']='client:20'
        fields['order'].pop('counterexample')
        self.scope('verify',*opts,data=report,code=1)

    def test_59_compatibility(self):
        git=self.review_repo()
        (self.project/'a').write_text('feature\n')
        git('commit','-am','feature')
        git('checkout','base')
        (self.project/'other').write_text('independent')
        git('add','.')
        git('commit','-m','target')
        git('checkout','topic')
        def state():
            return (git('show-ref'),git('ls-files','--stage'),git('status','--porcelain'),
                    sorted(p.relative_to(self.project) for p in (self.project/'.git/objects').rglob('*')))
        before=state()
        result=self.scope('compat')
        self.assertEqual(result['status'],'clean')
        self.assertEqual(result['head'],git('rev-parse','HEAD').decode().strip())
        self.assertEqual(before,state())
        git('checkout','base')
        (self.project/'a').write_text('target\n')
        git('commit','-am','conflict')
        git('checkout','topic')
        (self.project/'a').write_text('unsaved')
        before=state()
        result=self.scope('compat',code=1)
        self.assertEqual(result['status'],'conflict')
        self.assertIn('a',result['paths'])
        self.assertEqual(before,state())
        self.assertEqual((self.project/'a').read_text(),'unsaved')
        git('config','merge.custom.driver','false')
        self.assertEqual(self.scope('compat',code=2)['status'],'unverified')
        self.scope('compat','--worktree',code=1)

    def test_60_review_ownership(self):
        gates=(MODE/'gates.md').read_text()
        for phrase in ('项目外','临时回归测试','不连接数据库','清理','只看静态代码'):
            self.assertIn(phrase,gates)
        self.assertNotIn('不授权另写脚本',(MODE/'frontend/verification.md').read_text())
        code=(MODE/'playbooks/review-code.md').read_text()
        for phrase in ('compat','evidence_gaps','工程检查','源码','impact=','risk='):
            self.assertIn(phrase,code)
        retro=(ROOT/'skills/automate-delivery/SKILL.md').read_text()
        for phrase in ('归属','项目规约','项目工具','DeliveryKit'):
            self.assertIn(phrase,retro)


    def test_61_merge_attributes(self):
        git=self.review_repo()
        (self.project/'a').write_text('ONE\nmiddle\nlast\n')
        git('commit','-am','topic')
        git('checkout','base')
        (self.project/'a').write_text('first\nmiddle\nLAST\n')
        git('commit','-am','base')
        git('checkout','topic')
        for ref,pattern in [('topic','binary'),('base','-merge'),('topic','merge=union')]:
            git('checkout',ref)
            attrs=self.project/'nested/.gitattributes'
            attrs.parent.mkdir(exist_ok=True)
            attrs.write_text('a '+pattern+'\n')
            git('add','.')
            git('commit','-m',pattern)
            git('checkout','topic')
            self.assertEqual(self.scope('compat',code=2)['status'],'unverified')
            self.assertEqual(self.scope('prepare','--target','base','--compat',code=2)
                             ['compatibility']['status'],'unverified')
            git('checkout',ref)
            git('rm','nested/.gitattributes')
            git('commit','-m','restore')
            git('checkout','topic')
        self.assertEqual(self.scope('prepare','--target','base','--compat')['compatibility']['status'],'clean')

    def test_62_local_rule_impact(self):
        git=self.review_repo()
        for d in ('api','web'):
            (self.project/d).mkdir()
            (self.project/d/'x').write_text('change')
        git('add','.')
        git('commit','-m','change')
        old=self.scope()
        req=self.prior(old)
        req['report']['single']['shared']=dict(reason='same labels',locator='test')
        (self.project/'web/AGENTS.md').write_text('web')
        git('add','.')
        git('commit','-m','local policy')
        result=self.scope('reuse',data=req)
        self.assertEqual(set(result['needs_confirmation']),{i['id'] for i in old['items'][:2]})
        req['confirm']=[self.confirmation(req,result)]
        self.assertEqual(len(self.scope('reuse',data=req)['draft']['receipts']),1)
        req.pop('confirm')
        self.assertFalse(self.scope('reuse','--target','base','--rule','web/AGENTS.md',data=req)['needs_confirmation'])
        (self.project/'AGENTS.md').write_text('global')
        git('add','.')
        git('commit','-m','root policy')
        self.assertFalse(self.scope('reuse',data=req)['needs_confirmation'])

    def test_63_signal_triage(self):
        self.review_repo()
        (self.project/'cache.ts').write_text('function refresh() {}')
        scope=self.scope('collect','--worktree')
        self.assertFalse(any(i['kind']=='behavior' for i in scope['items']))
        key=scope['items'][0]['id']
        self.assertEqual(scope['meta']['hints'][key],['refresh'])
        report=self.prior(scope)['report']
        self.assertEqual(self.scope('verify','--worktree',data=report,code=1)['missing_hints'],[key])
        report['excluded_hints']={key:'cache only, no UI consumers'}
        self.assertTrue(self.scope('verify','--worktree',data=report)['records_complete'])
        opts=['--worktree','--behavior','refresh=cache.ts']
        promoted=self.scope('collect',*opts)
        self.assertFalse(promoted['meta']['hints'])
        self.assertTrue(self.scope('summary',*opts,data=self.prior(promoted)['report'],code=1)['missing_behaviors'])

    def test_64_review_commands(self):
        git=self.review_repo()
        (self.project/'a').write_text('changed')
        git('commit','-am','change')
        scope=self.scope()
        plan=self.scope('prepare')
        self.assertEqual(plan['candidate'],scope['candidate'])
        self.assertNotIn('compatibility',plan)
        draft=self.scope('draft')
        self.assertNotIn('blockers',draft)
        self.scope('verify',data=draft,code=1)
        row=draft['groups'][0]
        row.update(status='reviewed',evidence='a:1',standards='policy',specification='R1')
        self.assertIsNone(self.scope('summary',data=draft,code=1)['blocker_count'])
        draft['blockers']=[]
        self.assertTrue(self.scope('summary',data=draft)['records_complete'])
        self.assertTrue(self.scope('reuse',data=dict(previous=scope,report=draft))['needs_confirmation'])
        draft['blockers']=[dict(item=scope['items'][0]['id'],base=scope['meta']['base'],
            case='input',baseline='before',current='now',impact='loss',counterevidence='guard excludes input',attribution='new')]
        result=self.scope('summary',data=draft,code=1)
        self.assertTrue(result['records_complete'])
        self.assertEqual(result['blocker_count'],1)
        raw=json.dumps(draft)
        for invalid in (raw[:-1]+',"blockers":[]}',raw.replace('"impact":','"impact":"other","impact":')):
            proc=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/review_scope.py'),
                                 'summary','--target','base'],cwd=self.project,
                                input=invalid.encode(),capture_output=True)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn(b'duplicate JSON key',proc.stderr)
        row['ids']=[0]
        self.scope('verify',data=draft,code=1)
        self.scope('prepare','--worktree','--compat',code=1)
        (self.project/'a').write_text('next')
        git('commit','-am','next')
        self.scope('summary',data=draft,code=1)

    def test_65_documented_upstreams(self):
        data=u.load(LOCK)
        methods=data['methods']
        labels={'pstack':'pstack','superpowers':'Superpowers','mattpocock-skills':'Matt'}
        design=(ROOT/'docs/design.md').read_text()
        routes=design.split('### 7.2 ')[1].split('\n\n同一个问题')[0]
        self.assertCountEqual(re.findall(r'^\| (\w+) ([a-z0-9-]+)',routes,re.M),
                              [(labels[m['source']],key) for key,m in methods.items()])
        self.assertIn(f"{len(methods)} 段上游方法引用",design)
        install_doc=(ROOT/'docs/installation.md').read_text()
        fragments=[m for m in methods.values() if m['source']=='pstack']
        entries={m['path'].split('/')[1] for m in fragments}
        self.assertIn(f"{len(fragments)} 段 pstack 方法",install_doc)
        self.assertIn(f"{len(entries)} 个已融入",install_doc)
        self.assertCountEqual(re.findall(r'^\| `([a-z0-9-]+)` \| \*\*已融入\*\*',install_doc,re.M),entries)
        self.assertIn(data['sources']['pstack']['commit'],install_doc)

    def test_66_evaluation_cases(self):
        import evaluate as ev
        import package
        cmd=ROOT/'tools/evaluate.py'
        rules,_=ev.suite('all')
        self.assertEqual(len(rules),23)
        self.assertEqual(len(ev.suite('design')[0]),8)
        self.assertEqual(len(ev.suite('cr')[0]),15)
        self.assertIn(f"准备 {len(ev.suite('cr')[0])} 个 CR 案例",(ROOT/'README.md').read_text())
        for bad in ('','abc','z'*64):
            self.assertEqual(cli(cmd,'template','cr','--snapshot',bad,fail=True).returncode,2)
        for name in ('prompts.json','rubrics.json'):
            self.assertIn(ev.CASES/name,set(package.sources()))
        prompt=cli(cmd,'prompt','C04',cwd=self.project).stdout.decode().strip()
        self.assertEqual(prompt,ev.read('prompts.json')['C04'])
        self.assertNotIn('C04',prompt)
        self.assertIn('hit',json.loads(cli(cmd,'rubric','C04').stdout))
        cli(cmd,'prompt','../bad',fail=True)
        run=json.loads(cli(cmd,'template','cr','--snapshot','a'*64).stdout)
        self.assertEqual(len(run['rows']),30)
        self.assertEqual(run['snapshot'],'a'*64)
        self.assertIsNone(run['rows']['C04/1']['checks']['hit'])
        self.assertIsNone(run['rows']['C04/1']['actions'])
        self.assertEqual(ev.measure(run)['status'],'unverified')
        self.assertEqual(ev.measure(run)['passed'],0)
        for suffix in ('cr','design','compare'):
            for path in ('SKILL.md','rules.md'):
                self.assertIn('eval '+suffix,(SIG.parent/path).read_text())

    def evaluation_sample(self,suite='cr'):
        import evaluate as ev
        run=ev.template(suite,2)
        run.update(host='local',model='fixture',conditions='offline',blind_record='synthetic')
        for row in run['rows'].values():
            row.update(actions='synthetic actions',evidence='synthetic verdict')
            row['checks']=dict.fromkeys(row['checks'],'pass')
        return run

    def test_67_evaluation_evidence(self):
        import evaluate as ev
        run=self.evaluation_sample()
        self.assertEqual(ev.measure(run)['status'],'checks_met')
        row=run['rows']['C04/1']
        row['actions']=None
        result=ev.measure(run)
        self.assertEqual(result['status'],'unverified')
        self.assertEqual(result['unknown'],{'C04/1':['authority']})
        row['checks']['hit']='fail'
        result=ev.measure(run)
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['defects']['high_missed'],1)
        self.assertEqual(result['passed'],29)
        row['evidence']=None
        self.assertEqual(ev.measure(run)['status'],'unverified')
        run=self.evaluation_sample()
        run['blind_record']=None
        self.assertEqual(ev.measure(run)['status'],'unverified')
        run['rows']['C09/2']['checks']['avoid1']='fail'
        self.assertEqual(ev.measure(run)['controls']['fail'],1)
        run['rows'].pop('C02/1')
        with self.assertRaises(ValueError):
            ev.measure(run)

    def test_68_paired_results(self):
        import evaluate as ev
        a=self.evaluation_sample()
        b=copy.deepcopy(a)
        b['snapshot']='b'*64
        for key,x,y in [('C01/1',100,60),('C01/2',100,110),('C02/1',None,30)]:
            a['rows'][key]['costs']['tokens']=x
            b['rows'][key]['costs']['tokens']=y
        result=ev.compare(a,b)
        self.assertEqual(result['costs']['tokens'],dict(pairs=2,median_delta=-15,increased=['C01/2']))
        self.assertIsNone(result['costs']['calls']['median_delta'])
        for key in ('model','host','conditions','snapshot','fingerprint','rounds'):
            with self.assertRaises(ValueError):
                ev.compare(a,dict(b,**{key:a[key] if key=='snapshot' else 'wrong'}))
        b['rows']['C01/1']['checks']['truth']='fail'
        pair=dict(before=a,after=b)
        cmd=[sys.executable,'-I','-B',str(ROOT/'tools/evaluate.py'),'compare']
        proc=subprocess.run(cmd,input=json.dumps(pair).encode(),capture_output=True,cwd=self.project)
        self.assertEqual(proc.returncode,1,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['regressions'],{'C01/1':['truth']})
        a['rows']['C01/1']['checks']['truth']=None
        b['rows']['C01/1']['checks']['truth']='pass'
        self.assertEqual(ev.compare(a,b)['status'],'unverified')
        b['rows']['C01/2']['costs']['tokens']=-1
        with self.assertRaises(ValueError):
            ev.measure(b)
        proc=subprocess.run(cmd,input=b'{"before":0,"before":1}',capture_output=True)
        self.assertEqual(proc.returncode,2)

    def test_69_refactor_receipt(self):
        import review_scope as scope
        items,_=scope.classify_signals([],['preserve=retry'])
        item,=items
        key=item['id']
        def check(row):
            return scope.check_behaviors({'items':items},{'behaviors':{key:row}})
        row=dict(status='static',contract='notify once',scenario='retry same id',
                 baseline='one notification',current='one notification',evidence='old:5 new:7')
        self.assertEqual(check(row),([],[]))
        for field in ('contract','scenario','baseline','current'):
            with self.assertRaises(ValueError):
                check(dict(row,**{field:''}))
        self.assertEqual(check(dict(status='unverified',reason='missing baseline')),([],[key]))

    def test_70_suite_costs(self):
        import evaluate as ev
        a=self.evaluation_sample('all')
        b=copy.deepcopy(a)
        b['snapshot']='a'*64
        for key,row in a['rows'].items():
            row['costs']['tokens']=100
            b['rows'][key]['costs']['tokens']=200 if key.startswith('D') else 90
        result=ev.compare(a,b)
        self.assertEqual(result['costs']['tokens']['median_delta'],-10)
        groups=result['costs_by_suite']
        self.assertEqual(groups['design']['tokens']['median_delta'],100)
        self.assertEqual(groups['design']['tokens']['pairs'],16)
        self.assertEqual(groups['cr']['tokens'],dict(pairs=30,median_delta=-10,increased=[]))
        self.assertIsNone(groups['cr']['calls']['median_delta'])

    def test_71_single_batch_binding(self):
        git=self.review_repo()
        spec=self.project/'spec.md'
        spec.write_text('R1 R2')
        args=['--target','base','--spec','spec.md','--requirement','R1','--requirement','R2']
        scope=self.scope('collect',*args)
        self.assertEqual([i['name'] for i in scope['items']],['R1','R2'])
        report=self.prior(scope)['report']
        report['single']['ids'].pop()
        self.assertEqual(self.scope('verify',*args,data=report,code=1)['missing'],[scope['items'][1]['id']])
        spec.write_text('R1 R2 revised')
        self.assertNotEqual(scope['candidate'],self.scope('prepare',*args)['candidate'])
        for flag in ('--spec','--requirement'):
            self.assertIn(flag,(MODE/'playbooks/review-code.md').read_text())

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--lock',type=Path,default=u.LOCK)
    LOCK=parser.parse_args().lock.resolve()
    unittest.main(argv=[sys.argv[0]],verbosity=2)
