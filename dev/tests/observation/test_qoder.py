from datetime import timedelta
import json
from lib.observation import session_events as events
from tests.support import KitCase, OBS, SIG, NOW, cli, SENTINEL


class ObservationQoderTests(KitCase):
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
