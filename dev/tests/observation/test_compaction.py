"""Synthetic compaction markers. No access to host session stores."""
from datetime import timedelta
import json

from lib.observation import session_events as events
from tests.support import KitCase, NOW, OBS, SENTINEL, cli


def marker(ident=None):
    if ident:
        item = dict(type='ContextCompaction', id=ident, summary=SENTINEL)
        return dict(type='event_msg', timestamp=NOW.isoformat(),
                    payload=dict(type='item_completed', item=item))
    return dict(type='compacted', timestamp=NOW.isoformat(), payload=dict(message=SENTINEL))


class CompactionTests(KitCase):
    def method(self, ident, **kwargs):
        return self.workflow_call(ident, 'python3 tools/upstream.py method brainstorming', '', **kwargs)

    def observe(self, *rows):
        data = cli(OBS, self.log(*rows), cwd=self.project).stdout
        self.assertNotIn(SENTINEL, data.decode())
        return json.loads(data)

    def test_pair_replay_and_crossing_result(self):
        call, result = self.method('b')
        stats = self.observe(*self.method('a'), call, marker(), marker('id'), marker('id'),
                             result, *self.method('c'))
        flow = stats['workflow']
        self.assertEqual(flow['compactions'], [dict(event=4, segment_before=1, segment_after=2)])
        self.assertEqual([s['segment'] for s in flow['steps']], [1,1,2])
        self.assertEqual(flow['steps'][1]['result'], 7)
        self.assertEqual(stats['gaps'], 0)
        self.assertNotIn('inputs', stats['observed'])
        row, = flow['skills']
        self.assertEqual(row['segment_counts'], {'1':2,'2':1})
        self.assertEqual((row['same_segment_reloads'],row['cross_segment_reloads']), (1,1))

    def test_separate_boundaries_and_exclusions(self):
        skipped = self.workflow_call('s','python3 tools/upstream.py method brainstorming --seen abc','')
        rows = [marker('first'), marker(), marker('second'), *self.method('a',code=1),
                *skipped, *self.method('b')[:1]]
        flow = self.observe(*rows)['workflow']
        self.assertEqual([c['event'] for c in flow['compactions']], [1,3])
        self.assertEqual(flow['skills'][0]['segment_counts'], {})
        self.assertEqual(flow['skills'][0]['statuses'], dict(skipped=1,failed=1,pending=1))

    def test_invocation_is_not_a_read_and_breaks_marker_pair(self):
        invoke, result = self.workflow_call('invoke','','')
        invoke['payload'].update(name='Skill',arguments=dict(skill='team:lint'))
        read = 'cat /private/skills/team:lint/SKILL.md'
        stats = self.observe(*self.workflow_call('read',read,''), marker('first'),
                             invoke, result, marker(), dict(type='world_state'),
                             marker('second'), *self.workflow_call('again',read,''))
        flow = stats['workflow']
        self.assertNotIn('team:lint',str(stats))
        self.assertEqual([c['event'] for c in flow['compactions']], [3,6])
        row, = flow['skills']
        self.assertEqual(row['segment_counts'], {'1':1,'3':1})
        self.assertEqual(row['invocation_segment_counts'], {'2':1})
        self.assertEqual((row['same_segment_reloads'],row['cross_segment_reloads']), (0,1))

    def test_window_excludes_untimed_and_older_markers(self):
        old = dict(marker('old'),timestamp=(NOW-timedelta(days=2)).isoformat())
        untimed = marker()
        del untimed['timestamp']
        log = self.log(old,*self.method('a'),untimed,*self.method('b'))
        stats = events.signals([log],self.project,NOW-timedelta(days=1),NOW)
        flow = stats['summaries'][0]['workflow']
        self.assertEqual(flow['compaction_status'],'not_observed')
        self.assertEqual(flow['compactions'],[])
        self.assertEqual(flow['skills'][0]['segment_counts'],{'1':2})
        self.assertEqual(stats['untimed'],1)

    def test_window_and_session_isolation(self):
        early = self.method('old',when=NOW-timedelta(days=2))
        one = self.log(*early,marker(),*self.method('a'),sid='one')
        two = self.log(*self.method('b'),sid='two')
        stats = events.signals([one,two],self.project,NOW-timedelta(days=1),NOW)
        flows = [s['workflow'] for s in stats['summaries']]
        self.assertEqual([f['compaction_status'] for f in flows], ['observed','not_observed'])
        self.assertEqual(flows[0]['compactions'][0]['event'], 3)
        self.assertEqual([f['skills'][0]['cross_segment_reloads'] for f in flows], [0,0])
        self.assertEqual(stats['workflow']['actions'], {'method':2})
