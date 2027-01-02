"""Synthetic cross-host regression cases. Never read the operator's session store."""
from datetime import timedelta
import json
import shutil
import subprocess
from unittest import skipUnless
from unittest.mock import patch

from lib.observation import session_events as events
from tests.support import KitCase, NOW, OBS, SENTINEL, SIG, cli, message


def change(ident, *names, status='completed'):
    item = dict(type='FileChange', id=ident, status=status,
                changes={name: {'content': SENTINEL} for name in names})
    return dict(type='event_msg', payload=dict(type='item_completed', item=item))


class BatchTests(KitCase):
    def summary(self, *logs):
        return events.signals(logs, self.project, NOW-timedelta(days=1), NOW)

    @skipUnless(shutil.which('zstd'), 'requires optional zstd command')
    def test_compressed_equivalence_corruption_and_duplicates(self):
        plain = self.log(message(), *self.workflow_call('a', 'echo '+SENTINEL, 'x'*150000))
        compressed = plain.with_suffix('.jsonl.zst')
        data = subprocess.check_output(['zstd', '-qc', str(plain)])
        compressed.write_bytes(data)
        self.assertEqual(self.summary(plain), self.summary(compressed))
        self.assertEqual(self.summary(plain, compressed)['duplicate'], 1)
        self.assertEqual(cli(OBS, plain, cwd=self.project).stdout,
                         cli(OBS, compressed, cwd=self.project).stdout)
        compressed.write_bytes(data[:-2])
        bad = self.summary(compressed)
        self.assertEqual((bad['rejected'],bad['in_window']), (1,0))
        cli(OBS, compressed, cwd=self.project, fail=True)

    def test_rejections_are_private(self):
        missing = self.log(message(),cwd=self.base/SENTINEL)
        mixed = self.log(dict(type='turn_context',payload=dict(cwd=str(self.base))),sid='mixed')
        stats = self.summary(missing,mixed)
        self.assertEqual(stats['rejection_reasons'], {'missing_path':1, 'outside_project':1})
        self.assertNotIn(SENTINEL,str(stats))

    def test_linked_worktree_only_when_requested(self):
        git = self.review_repo()
        tree = self.base/'linked checkout'
        git('worktree','add','--detach',str(tree))
        log = self.log(message(),cwd=tree)
        self.assertEqual(self.summary(log)['rejected'],1)
        cli(OBS,'--worktree',tree,log,cwd=self.project)
        cli(SIG,'--worktree',tree,log,cwd=self.project)
        cli(OBS,'--worktree',self.base,log,cwd=self.project,fail=True)
        marker = tree/'.git'
        original = marker.read_bytes()
        marker.unlink()
        cli(OBS,'--worktree',tree,log,cwd=self.project,fail=True)
        marker.write_bytes(original)
        nested = tree/'nested'
        nested.mkdir()
        (nested/'.git').touch()
        bad = self.log(dict(type='turn_context',payload=dict(cwd=str(nested))),cwd=tree)
        cli(OBS,'--worktree',tree,bad,cwd=self.project,fail=True)

    def test_missing_decoder(self):
        log = self.base/'bad.jsonl.zst'
        log.write_bytes(b'invalid')
        with patch('shutil.which',return_value=None):
            self.assertEqual(self.summary(log)['rejection_reasons'],{'decoder_unavailable':1})

    def test_multiple_targets_and_duplicate_events(self):
        first = change('a',SENTINEL,'b')
        rows = [first,first,change('b','c','b',SENTINEL),change('c','d')]
        stats = events.aggregate(rows)
        self.assertEqual(stats['activity']['repeat_write_targets'],1)
        self.assertEqual(stats['observed']['write_ok'],3)
        self.assertNotIn(SENTINEL,str(stats))
        self.assertNotIn('repeat_write_targets',events.aggregate([first])['activity'])

    def test_repeat_context_and_cli_completion(self):
        def item(stage,ident,paths):
            return dict(type='item.'+stage,item=dict(type='file_change',id=ident,
                        changes=[{'path':path} for path in paths],status='completed'))
        rows = [change('a','x'),change('b','x')]+self.workflow_call('t','pnpm test','',1)
        rows += [item('started','c',[]),item('completed','c',['x']),item('completed','c',['x'])]
        summary = events.aggregate(rows)
        self.assertEqual(summary['activity']['repeat_write_targets'],2)
        self.assertEqual(summary['repeat_context'],{'no_prior_result':1,'after_failed_test':1})

    def test_partial_target_list_counts_once_per_operation(self):
        def item(stage,ident,*paths):
            return dict(type='item.'+stage,item=dict(type='file_change',id=ident,
                        changes=[{'path':p} for p in paths],status='completed'))
        rows = [change('a','x'),item('started','b','y'),item('completed','b','y','x','z'),
                item('started','c','z'),item('completed','c','z','x')]
        self.assertEqual(events.aggregate(rows)['activity']['repeat_write_targets'],2)
        self.assertNotIn('repeat_write_targets',events.aggregate(rows[1:3])['activity'])

    def test_retry_requires_known_matching_commands(self):
        def command(ident,code,**fields):
            return dict(type='item.completed',item=dict(type='command_execution',
                        id=ident,exit_code=code,**fields))
        for left,right in [({},{}),(dict(command='make',cwd='/a'),dict(command='make',cwd='/b'))]:
            stats = events.aggregate([command('a',1,**left),command('b',0,**right)])
            self.assertEqual(stats['observed'],{'shell_calls':2,'errors':1})
            self.assertEqual(stats['retries'],{})

    def test_discovery_rejects_subagent_despite_stale_index(self):
        path = self.log(message())
        header,row = path.read_text().splitlines()
        meta = json.loads(header)
        meta['payload']['source'] = {'subagent':{'thread_spawn':{}}}
        path.write_text(json.dumps(meta)+'\n'+row+'\n')
        result = events.signals({path:'codex'}, self.project, NOW-timedelta(days=1), NOW)
        self.assertEqual((result['rejected'],result['sessions']),(1,0))

    def test_retry_evidence_and_outcomes(self):
        def run(i,code):
            return self.workflow_call(str(i),'make check',SENTINEL,code)
        rows = run(1,1)+[change('a','f')]+run(2,1)+run(3,0)+run(4,0)
        stats = events.aggregate(rows)
        self.assertEqual(stats['activity']['retries_after_failure'],2)
        self.assertEqual(stats['retries'],{'after_write':{'failed':1},'unverified':{'ok':1}})
        self.assertNotIn(SENTINEL,str(stats))
        self.assertEqual(self.summary(self.log(*rows))['summaries'][0]['retries'],
                         {'unverified':{'failed':1,'ok':1}})
        setup = self.workflow_call('env','pnpm install','',0)
        for argv in (['/bin/zsh','-lc','pnpm install'],['pnpm','install']):
            item = dict(type='CommandExecution',id='prep',command=argv,exit_code=0)
            prep = dict(type='event_msg',payload=dict(type='item_completed',item=item))
            self.assertEqual(events.aggregate(run(1,1)+[prep]+run(2,0))['retries'],
                             {'after_setup':{'ok':1}})
        both = run(1,1)+[change('x','a')]+setup+run(2,0)
        self.assertEqual(events.aggregate(both)['retries'],{'after_both':{'ok':1}})
        self.assertEqual(events.aggregate(run(1,1)+setup+run(2,0))['retries'],
                         {'after_setup':{'ok':1}})
        self.assertEqual(events.aggregate(run(1,1)+[change('a','f',status='failed')]+run(2,1)[:1])['retries'],
                         {'unverified':{'pending':1}})

    def test_worktree_discovery_is_project_and_window_scoped(self):
        from lib.observation.discovery import discover
        import sqlite3
        home = self.base/'mock-home'
        logs = home/'.codex/sessions'
        logs.mkdir(parents=True)
        with sqlite3.connect(home/'.codex/state_5.sqlite') as db:
            db.execute('create table threads(cwd,source,rollout_path,created_at,updated_at)')
            for name,cwd,source,age in [('ok',self.project,'cli',0),('foreign',self.base,'cli',0),
                                        ('old',self.project,'cli',5),('agent',self.project,'subagent',0)]:
                stamp = (NOW-timedelta(days=age)).timestamp()
                db.execute('insert into threads values(?,?,?,?,?)',
                           (str(cwd),source,str(logs/(name+'.jsonl')),stamp,stamp))
        (logs/'ok.jsonl.zst').touch()
        folder = home/'.qoder/projects'/str(self.project).replace('/','-')
        folder.mkdir(parents=True)
        import os
        (folder/'one.jsonl').touch()
        os.utime(folder/'one.jsonl',(NOW.timestamp(),NOW.timestamp()))
        (folder/'old.jsonl').touch()
        os.utime(folder/'old.jsonl',(0,0))
        files = discover(home,(self.project,),NOW-timedelta(days=1),NOW,['codex','qoder'])
        self.assertEqual(set(files),{logs/'ok.jsonl.zst',folder/'one.jsonl'})

        shutil.copyfile(self.log(message()),folder/'one.jsonl')
        rows = self.native_log()[:3]
        rows[2]['timestamp'] = NOW.isoformat()
        (folder/'valid.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
        for name in ('one','valid'):
            os.utime(folder/(name+'.jsonl'),(NOW.timestamp(),NOW.timestamp()))
        start = NOW-timedelta(days=1)
        found = discover(home,(self.project,),start,NOW,['qoder'])
        result = events.signals(found,self.project,start,NOW)
        self.assertEqual(result['rejection_reasons'],{'host_mismatch':1})
        self.assertEqual(result['sessions'],1)

    def test_explicit_discovery_limits(self):
        cli(SIG,cwd=self.project,fail=True)
        for arg in ('--semantic','--skill-names','--focus=S1:E1',self.log()):
            cli(SIG,'--discover','codex',arg,cwd=self.project,fail=True)

    def test_multi_intent(self):
        for text,expected in [
            ('你的专业建议是什么？',{'给出推荐'}),
            ('按专业建议处理',{'采纳建议'}),
            ('第一项暂缓，其余按建议修复',{'部分采纳','暂缓决定'}),
            ('先给出专业建议，然后按建议修复',{'给出推荐','采纳建议'}),
            ('核实下，有问题则修复，完成后再审核一次',{'核实后执行','再次审核'}),
            ('还是上传失败了',{'结果未生效'}),
            ('不要按建议处理',set()),
        ]:
            with self.subTest(text=text):
                result = self.summary(self.log(message(text=text)))
                self.assertEqual(set(result['signals']),expected)
                self.assertNotIn(text,json.dumps(result,ensure_ascii=False))

    def test_exit_130_is_independent_of_test_assertions(self):
        calls = []
        for i,(code,output) in enumerate([(0,''),(1,'AssertionError: bad'),(1,'error TS2345:'),
                                          (1,'ERROR Unknown option: --x'),(1,'[ERROR] fetch failed'),
                                          (130,''),(1,'exit_code=130'),(None,'')]):
            calls.extend(self.workflow_call(str(i),'pnpm test',output,code))
        result = self.summary(self.log(*calls))
        self.assertEqual(result['test_outcomes'],dict(passed=1,assertion_failed=1,compile_failed=1,
                         invocation_error=1,fetch_error=1,interrupted=1,unknown=2))
        self.assertEqual(result['summaries'][0]['workflow']['steps'][5]['status'],'failed')
        self.assertNotIn('TS2345',str(result))

    def test_interruption_in_completed_item(self):
        item = dict(type='CommandExecution',command=['pnpm','test'],id='run',
                    exit_code=130,status='failed',aggregated_output='')
        event = dict(type='event_msg',payload=dict(type='item_completed',item=item))
        step = events.aggregate([event])['workflow']['steps'][0]
        self.assertEqual(step['test_outcome'],'interrupted')
        self.assertEqual(step['status'],'failed')

    def test_clarification_does_not_prove_correction(self):
        for text in ('我的意思是这个发送收据的功能是否有必要','我的意思是，报价同时创建预约'):
            self.assertEqual(events.intent_labels(text),{'补充说明'})
        self.assertEqual(events.intent_labels('你理解错了，我的意思是保留原订单'),{'明确纠正'})
        self.assertEqual(events.intent_labels('是不是理解错了？'),set())
        self.assertEqual(events.intent_labels('如果还是上传失败怎么办？'),set())
        self.assertEqual(events.intent_labels('你说已修复，但还是报错'),{'结果未生效','承诺后反馈'})

    def test_clarifications_questions_and_separate_sentences(self):
        for text in ('你理解错了吗？','如果你理解错了，怎么办','我理解错了，继续','你是不是理解错了，解释下'):
            self.assertNotIn('明确纠正',events.intent_labels(text))
        self.assertNotIn('承诺后反馈',events.intent_labels('你说已修复登录。另一个页面还是报错'))
        self.assertNotIn('承诺后反馈',events.intent_labels('你说已修复登录？另一个页面还是报错'))
        self.assertNotIn('明确纠正',events.intent_labels('你理解错了？'))
        self.assertIn('结果未生效',events.intent_labels('还是上传失败了。如果还是失败怎么办？'))
        self.assertIn('明确纠正',events.intent_labels('你理解错了，我说的是订单'))

    def test_feedback_boundaries(self):
        for text,expected in [
            ('你理解错了我的意思', {'明确纠正'}),
            ('你误解了需求，我的意思是保留订单', {'明确纠正'}),
            ('你理解错了我的意思吗？', set()),
            ('你理解错了 ？', set()),
            ('假设还是上传失败怎么办？', set()),
            ('你说已修复，但还是报错，如果下次还是报错怎么办？', {'结果未生效','承诺后反馈'}),
            ('如果重新安装应用并且清理缓存之后还是报错怎么办？', set()),
            ('你说要等到修好了再提交，但现在还是报错', {'结果未生效'}),
            ('你之前说登录已经修好了，但还是报错', {'结果未生效','承诺后反馈'}),
        ]:
            with self.subTest(text=text):
                self.assertEqual(events.intent_labels(text),expected)

    def test_interruption_is_not_a_failed_assertion_on_repeat(self):
        rows = [change('a','x')] + self.workflow_call('t','pnpm test','AssertionError: stale',130)
        summary = events.aggregate(rows+[change('b','x')])
        self.assertEqual(summary['repeat_context'],{'unknown_test_result':1})
        self.assertEqual(summary['coverage']['failure_kinds'],{'interrupted':1})
