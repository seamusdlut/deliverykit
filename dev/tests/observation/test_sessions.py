from tests.upstream.support import reading_references, reference_names
from datetime import datetime
from datetime import timedelta
import json
import subprocess
import upstream as u
from lib.observation import session_events as events
from tests.support import KitCase, LOCK, MODE, NOW, OBS, ROOT, SENTINEL, SIG, cli, message


class ObservationSessionsTests(KitCase):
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
        cli(OBS,ROOT/'dev/tests/fixtures/codex/cli.jsonl',fail=True,cwd=self.project)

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
        self.assertTrue({'摘要优先','需要详解','方案前置','业务建模','独立核实',
                         '给出推荐','范围含混','验收依据','明确纠正'} <= events.SIGNALS.keys())

    def test_10_events(self):
        cli_log = (ROOT/'dev/tests/fixtures/codex/cli.jsonl').read_text().splitlines()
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
