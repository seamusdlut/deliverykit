from datetime import datetime, timedelta
import json
from lib.observation import session_events as events
from tests.support import KitCase, OBS, SIG, SENTINEL, cli


def call(i,name='Edit',target=SENTINEL):
    return dict(_host='qoder',_native_cli=True,type='assistant',message=dict(content=[
        dict(type='tool_use',id=i,name=name,input=dict(file_path=target,command='test'))]))


def result(i,data=None,text='',error=None):
    return dict(_host='qoder',_native_cli=True,type='user',toolUseResult=data,message=dict(content=[
        dict(type='tool_result',tool_use_id=i,content=text,is_error=error)]))


class CoverageTests(KitCase):
    def test_conflicts_and_paths(self):
        rows=[]
        for i,data in enumerate([dict(success=True),dict(success=False),dict(success=1),
                                 dict(filePath=SENTINEL,structuredPatch=[dict(lines=[])]),
                                 dict(filePath=SENTINEL,type='create',content=SENTINEL),
                                 dict(filePath='other',success=True),dict(success=True)],1):
            rows.extend([call(i),result(i,data,error=True if i==7 else None)])
        report=events.aggregate(rows)
        c=report['coverage']
        self.assertNotIn(SENTINEL,json.dumps(report))
        self.assertEqual(c['conflicts'],2)
        self.assertEqual(c['by_tool']['write_attempts'],dict(calls=7,ok=1,failed=2,unknown=4))
        self.assertEqual(c['sources'],dict(success=2,missing_status=1,matched_patch=1,
                                          matched_create=1,target_mismatch=1,is_error=1))

    def test_batch_orphan_pending_and_duplicate(self):
        batch=result('a',dict(success=True))
        batch['message']['content'].extend(result('b')['message']['content'])
        c=events.aggregate([call('a'),call('b'),batch,batch,call('c'),result('d')])['coverage']
        self.assertEqual((c['unknown_results'],c['pending'],c['unmatched_results']),(2,1,1))
        self.assertEqual(c['sources'],dict(batch_without_status=2))

    def test_recovery_is_same_target_and_after_failure(self):
        fail='File has not been read yet. Read it before writing.'
        rows=[call('e'),result('e',text=fail,error=True),call('r','Read'),result('r',dict(file={})),
              call('w'),result('w',dict(success=True)),call('x'),result('x',text=fail,error=True),
              call('t','Read','elsewhere'),result('t',dict(success=True)),call('y')]
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['recoveries'],{'read_required/read_unknown':{'ok':1},
                                         'read_required/no_read':{'pending':1}})
        self.assertEqual(c['retry_outcomes'],{'read_required':{'ok':1,'pending':1}})

    def test_native_diagnostics(self):
        rows=[call('a','Bash'),result('a',dict(processStarted=False,success=True)),
              call('b','Bash'),result('b',dict(exitCode=1),text='Bash not in code mode'),
              call('c','Bash'),result('c',text='Bash not in code mode',error=True),
              call('d'),result('d',text='File has been modified',error=True),
              call('e'),result('e',text='Parameter validation failed',error=True),
              call('f'),result('f',text='Sibling tool failed',error=True)]
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['failure_kinds'],dict(not_started=1,unknown=1,host_mode=1,
                                                 file_changed=1,validation=1,parallel=1))
        self.assertEqual(c['conflicts'],1)

    def test_reports_combine_without_host_leakage(self):
        log=self.base/'native.jsonl'
        log.write_text('\n'.join(map(json.dumps,self.native_log())))
        codex=self.log(*self.workflow_call('x','pytest','Bash not in code mode',1,datetime.now(events.TZ)-timedelta(minutes=1)))
        single=json.loads(cli(OBS,log,cwd=self.project).stdout)
        report=json.loads(cli(SIG,log,codex,cwd=self.project).stdout)
        self.assertEqual(report['summaries'][0]['coverage'],single['coverage'])
        c=report['coverage']
        self.assertEqual((c['sessions'],c['sessions_with_user_input']),(2,1))
        self.assertEqual((c['tool_calls'],c['matched_results'],c['unknown_results']),(7,7,1))
        self.assertEqual(c['by_tool']['shell_calls'],dict(calls=4,ok=1,failed=3))
        self.assertNotIn('host_mode',c['failure_kinds'])
        self.assertNotIn(SENTINEL,json.dumps(c))

    def test_overlapping_calls_do_not_create_retries(self):
        fail='File has not been read yet'
        rows=[call('a'),call('b'),result('a',text=fail,error=True),call('r','Read'),
              result('b',text=fail,error=True),result('r',dict(success=True)),
              call('c'),result('c',dict(success=True))]
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['overlapping_write_failures'],1)
        self.assertEqual(c['recoveries'],{'read_required/no_read':{'ok':1}})
        self.assertEqual(c['retry_outcomes'],{'read_required':{'ok':1}})

    def test_empty_window(self):
        c=events.signals([],self.project,datetime.now(events.TZ)-timedelta(days=1),
                         datetime.now(events.TZ))['coverage']
        self.assertEqual((c['sessions'],c['tool_calls'],c['matched_results']),(0,0,0))
        self.assertEqual(c['by_tool'],{})

    def test_native_stderr_is_diagnostic_only(self):
        rows=[call('x','Bash'),result('x',dict(exitCode=1,stdout='',stderr='Permission denied '+SENTINEL))]
        report=events.aggregate(rows)
        self.assertEqual(report['coverage']['failure_kinds'],dict(access=1))
        self.assertEqual(report['coverage']['failure_layers'],dict(access=1))
        self.assertNotIn(SENTINEL,json.dumps(report))

    def test_host_failures_across_commands(self):
        def shell(i,cmd):
            row=call(i,'Bash')
            row['message']['content'][0]['input']['command']=cmd
            return row
        def failed(i):
            return result(i,text='Bash not in code mode',error=True)
        rows=[shell('a',SENTINEL),failed('a'),call('r','Read'),result('r',dict(success=True)),
              shell('b','git status'),failed('b'),shell('c','git status'),failed('c'),
              shell('d','ls'),result('d',dict(exitCode=0))]
        report=events.aggregate(rows)
        self.assertNotIn(SENTINEL,json.dumps(report))
        self.assertEqual(report['coverage']['host_streaks'],dict(
            runs=1,cross_command=1,same_command=1,next_ok=1))
        self.assertEqual(report['retry_reasons'],dict(host_mode=1))

    def test_host_streak_boundaries(self):
        def failed(i):
            return result(i,text='Bash not in code mode',error=True)
        user=dict(_host='qoder',_native_cli=True,type='user',origin=dict(kind='human'),
                  humanInput=dict(mode='prompt',text=SENTINEL),message=dict(content=SENTINEL))
        for middle in ([user],[dict(_host='qoder',_native_cli=True,type='system',subtype='compact_boundary')],
                       [call('x','Bash'),result('x')],[call('x','Bash'),result('x',dict(exitCode=1))],
                       [call('x','Bash'),result('x',dict(processStarted=False))],
                       [call('x','Bash'),result('x',dict(exitCode=0))],
                       [call('x','Bash'),call('y','Bash'),failed('x'),failed('y')]):
            rows=[call('a','Bash'),failed('a'),*middle,call('b','Bash'),failed('b')]
            self.assertEqual(events.aggregate(rows)['coverage']['host_streaks'],{})

    def test_mismatched_read_is_not_success(self):
        for data in [dict(success=True,filePath='b'),dict(success=True,file=dict(filePath='b'))]:
            c=events.aggregate([call('r','Read','a'),result('r',data),call('e','Edit','a')])['coverage']
            self.assertEqual(c['conflicts'],1)
            self.assertEqual(c['by_tool']['read_calls']['unknown'],1)
            self.assertEqual(c['write_context']['initial/same/unknown/serial']['calls'],1)

    def test_assertion_text_is_not_host_diagnostic(self):
        rows=[call('a','Bash'),result('a',text='AssertionError: bash mode did not return code 0',error=True)]
        self.assertEqual(events.aggregate(rows)['coverage']['failure_kinds'],dict(assertion=1))

    def test_invalid_result_breaks_streak_and_cannot_match_integer(self):
        for invalid in (None,True,False,[],{}):
            rows=[call('a','Bash'),result('a',text='Bash not in code mode',error=True),
                  call(1),result(invalid,dict(success=True)),
                  call('b','Bash'),result('b',text='Bash not in code mode',error=True)]
            c=events.aggregate(rows)['coverage']
            self.assertEqual(c['unmatched_results'],1)
            self.assertEqual(c['by_tool']['write_attempts']['pending'],1)
            self.assertEqual(c['host_streaks'],{})

    def test_read_target_aliases_apply_to_workflow_and_coverage(self):
        path='/private/skills/team:lint/SKILL.md'
        for args in ({'path':path},json.dumps({'file_path':path}),json.dumps({'path':path})):
            row=call('r','Read')
            row['message']['content'][0]['input']=args
            for actual,status in (('elsewhere','unknown'),(path,'ok')):
                report=events.aggregate([row,result('r',dict(success=True,filePath=actual)),call('w','Edit',path)])
                self.assertEqual(report['workflow']['skills'][0]['statuses'],{status:1})
                self.assertEqual(report['coverage']['write_context']['initial/same/'+status+'/serial']['calls'],1)

    def test_process_errors_are_not_host_failures(self):
        rows=[]
        for i in (1,2):
            row=call(i,'Bash')
            row['message']['content'][0]['input']['command']=str(i)
            rows.extend([row,result(i,text='Error: bash script returned exit code 2 because mode is not supported',error=True)])
        rows.extend([call(3,'Bash'),result(3,text='AssertionError: validation failed',error=True)])
        c=events.aggregate(rows)['coverage']
        self.assertEqual(c['failure_kinds'],dict(unknown=2,assertion=1))
        self.assertEqual(c['host_streaks'],{})

    def test_blank_and_missing_call_ids_do_not_bridge_streaks(self):
        for bad in (None,'   ',False):
            rows=[call('a','Bash'),result('a',text='Bash not in code mode',error=True),
                  call(bad,'Bash'),call('b','Bash'),result('b',text='Bash not in code mode',error=True)]
            c=events.aggregate(rows)['coverage']
            self.assertEqual(c['tool_calls'],2)
            self.assertEqual(c['host_streaks'],{})

    def test_serialized_write_target_uses_same_path_for_recovery(self):
        rows=[]
        for i in (1,2):
            row=call(i,'Edit')
            row['message']['content'][0]['input']=json.dumps(dict(path=SENTINEL))
            rows.extend([row,result(i,dict(filePath=SENTINEL,success=i==2))])
        report=events.aggregate(rows)
        self.assertNotIn(SENTINEL,json.dumps(report))
        self.assertEqual(report['activity']['repeat_write_targets'],1)
        self.assertEqual(report['coverage']['files']['identical_edits'],1)
        self.assertEqual(report['coverage']['recoveries']['unknown/no_read']['ok'],1)

    def test_native_runner_uses_matched_process_evidence(self):
        for fields,expected in [
            (dict(exitCode=1,stderr='error TS2345: private'), 'compile_failed'),
            (dict(exitCode=130,stderr='AssertionError: stale'), 'interrupted'),
            (dict(interrupted=True), 'interrupted'),
            (dict(processStarted=False), 'unknown'),
        ]:
            start=call('t','Bash')
            start['message']['content'][0]['input']['command']='pnpm test'
            report=events.aggregate([start,result('t',fields,text='AssertionError: stale')])
            self.assertEqual(report['workflow']['steps'][0]['test_outcome'],expected)
            self.assertNotIn('private',str(report))
