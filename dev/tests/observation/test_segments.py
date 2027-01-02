"""Only synthetic native transcripts, including adversarial summary content."""
from datetime import timedelta
import json

from lib.observation import session_events as events
from tests.support import KitCase, NOW, SENTINEL, OBS, cli
from tests.observation.test_coverage import call, result


def marker(uid='one', trigger='auto', pre=500, post=120):
    return dict(_host='qoder',_native_cli=True,type='system',subtype='compact_boundary',
                uuid=uid,isCompactSummary=True,
                compactMetadata=dict(trigger=trigger,preTokens=pre,postTokens=post))


def summary(parent='one',uid='summary'):
    return dict(_host='qoder',_native_cli=True,type='user',uuid=uid,parentUuid=parent,
                origin=dict(kind='human'),humanInput=dict(mode='prompt',text=SENTINEL),
                message=dict(content=SENTINEL),isCompactSummary=True)


class SegmentTests(KitCase):
    def test_native_replay_orphans_and_metadata(self):
        rows=[marker(),marker(),summary(),summary(),summary(uid='second'),summary('unknown','other'),
              marker('two','manual',0,0),marker('three',SENTINEL,10,True)]
        report=events.aggregate(rows)
        self.assertNotIn(SENTINEL,json.dumps(report))
        flow=report['workflow']
        self.assertEqual(flow['compaction_status'],'observed')
        self.assertEqual([e['event'] for e in flow['compactions']],[1,7,8])
        self.assertEqual(flow['compactions'][0]['summary_event'],3)
        self.assertEqual(report['coverage']['compaction'],dict(boundaries=3,linked_summaries=1,
                         conflicting_summaries=1,orphan_summaries=1,auto=1,manual=1,unknown=1,
                         pre_tokens=500,post_tokens=120,token_pairs=1,tokens_unavailable=2))
        self.assertFalse(report['observed'])
        self.assertEqual(report['gaps'],0)

    def test_file_context_and_overlaps(self):
        rows=[call('a','Read'),result('a',dict(success=True)),marker(),call('b'),call('c'),
              result('b',text='File has not been read',error=True),result('c',dict(success=True)),
              call('d','Read'),marker('two'),result('d',dict(success=True)),call('e'),
              result('e',dict(success=True)),call('f','Bash'),marker('three'),
              result('f',dict(exitCode=1))]
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['write_context']['after/cross/ok/overlap']['read_required_failures'],1)
        self.assertEqual(c['write_context']['after/cross/ok/overlap']['calls'],2)
        self.assertEqual(c['write_context']['after/same/ok/serial']['ok'],1)
        self.assertEqual(c['compaction']['crossing_results'],2)
        self.assertEqual(c['files']['cross_segment_reads'],1)
        self.assertEqual(c['files']['cross_recovery_ok'],1)
        self.assertEqual(c['files']['identical_edits'],2)
        self.assertEqual(c['files']['identical_write_retries'],1)
        self.assertEqual(c['shell_context']['after']['failed'],1)

    def test_native_window_and_privacy(self):
        rows=self.native_log()
        log=self.base/'compact.jsonl'
        boundary=marker()
        boundary.pop('compactMetadata')
        for i,e in enumerate([boundary,summary()]):
            e.update(cwd=str(self.project),entrypoint='cli',isSidechain=False,
                     sessionId='native',timestamp=(NOW+timedelta(seconds=i)).isoformat())
            e.pop('_native_cli')
            e.pop('_host')
        log.write_text('\n'.join(map(json.dumps,[rows[0],boundary,e])))
        full=json.loads(cli(OBS,log,cwd=self.project).stdout)
        self.assertEqual(full['workflow']['compactions'][0]['trigger'],'unknown')
        self.assertNotIn('inputs',full['observed'])
        for offset in [0,1]:
            start=NOW+timedelta(seconds=offset-1)
            report=events.signals([log],self.project,start,start+timedelta(seconds=1),semantic=True)
            self.assertNotIn(SENTINEL,json.dumps(report))
            self.assertEqual(report['coverage']['compaction']['boundaries'],1-offset)
            self.assertEqual(report['coverage']['compaction']['orphan_summaries'],offset)
            self.assertEqual(report['eligible'],0)

    def test_unsupported_stream_and_cross_segment_skill(self):
        stream=events.aggregate([dict(marker(),_native_cli=False),dict(summary(),_native_cli=False)])
        self.assertEqual(stream['workflow']['compaction_status'],'unsupported')
        self.assertFalse(stream['observed'])
        read=call('a','Read','/private/skills/team:lint/SKILL.md')
        read2=call('b','Read','/private/skills/team:lint/SKILL.md')
        c=events.aggregate([read,marker(),result('a',dict(success=True)),
                            read2,result('b',dict(success=True))])['coverage']
        self.assertEqual(c['skill_repeats']['cross_segment_reads'],1)
        self.assertEqual(c['files']['same_segment_reads'],1)

    def test_conflicts_and_invalid_tokens(self):
        rows=[marker(),marker(trigger='manual'),summary(),summary('wrong'),
              marker('two',pre=-1),marker('three',pre='1000'),marker('four',pre=20,post=30)]
        report=events.aggregate(rows)
        counts=report['coverage']['compaction']
        self.assertEqual((counts['boundaries'],counts['token_pairs'],counts['tokens_unavailable']),(4,1,3))
        self.assertEqual((counts['conflicting_summaries'],counts['conflicting_boundaries']),(1,1))

    def test_codex_explicit_single_file_only(self):
        def change(i,paths):
            return dict(type='item.completed',item=dict(id=i,type='FileChange',status='completed',
                                                        changes=[dict(path=p) for p in paths]))
        rows=[change('a',[SENTINEL]),dict(type='compacted'),change('b',[SENTINEL]),
              change('c',[SENTINEL,'other'])]
        report=events.aggregate(rows)
        self.assertNotIn(SENTINEL,json.dumps(report))
        self.assertEqual(report['coverage']['files']['cross_segment_writes'],1)
        self.assertEqual(report['coverage']['write_context']['after/none/serial']['calls'],1)
        self.assertEqual(report['observed']['write_attempts'],3)

    def test_pending_reread_recovery_at_window_end(self):
        rows=[call('r','Read'),result('r',dict(success=True)),call('e'),
              result('e',text='File has not been read',error=True),marker(),
              call('r2','Read'),result('r2',dict(success=True)),call('e2')]
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['recoveries']['read_required/read_ok']['pending'],1)
        self.assertEqual(c['files']['cross_recovery_pending'],1)

    def test_replay_does_not_break_shell_streak(self):
        for replay in [marker(),summary()]:
            first=call('a','Bash')
            second=call('b','Bash')
            second['message']['content'][0]['input']['command']='ls'
            rows=[marker(),summary(),first,result('a',text='Bash not in code mode',error=True),
                  dict(replay,timestamp=NOW.isoformat()),second,
                  result('b',text='Bash not in code mode',error=True)]
            c=events.aggregate(rows)['coverage']
            self.assertEqual(c['compaction']['boundaries'],1)
            self.assertEqual(c['host_streaks'],dict(runs=1,cross_command=1))
