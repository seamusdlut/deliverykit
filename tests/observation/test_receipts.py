from lib.observation import session_events as events
import json
from datetime import timedelta
from tests.support import KitCase, NOW, OBS, SENTINEL, cli, message


class ReceiptsTests(KitCase):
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
