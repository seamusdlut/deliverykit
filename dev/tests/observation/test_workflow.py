from datetime import datetime
from datetime import timedelta
import json
import upstream as u
from lib.observation import session_events as events
from tests.support import KitCase, UP, OBS, SIG, MODE, NOW, cli, message, SENTINEL


class ObservationWorkflowTests(KitCase):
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
        self.assertEqual(plain['workflow'],dict(steps=[],reviews=[],compactions=[],compaction_status='not_observed'))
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
        self.assertEqual(private['skills'][0]['qualified_name'],'skill:X1')
        flow=json.loads(cli(OBS,'--skill-names',log,cwd=self.project).stdout)['workflow']
        self.assertEqual([s['via'] for s in flow['steps']],['select','read','invoke','read'])
        self.assertEqual(flow['skills'][0],dict(kind='skill',name='team:lint',count=3,
                         qualified_name='skill:team:lint',segment_counts={'1':1},invocation_segment_counts={},
                         same_segment_reloads=0,cross_segment_reloads=0,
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
        flow = stats['summaries'][0]['workflow']
        self.assertEqual(flow['compaction_status'],'unsupported')
        self.assertEqual(flow['skills'][0]['via'],dict(read=1,invoke=1))
        self.assertEqual(flow['skills'][0]['same_segment_reloads'],0)

    def test_same_name_method_and_skill(self):
        log=self.log(*self.workflow_call('fragment','python3 tools/upstream.py method brainstorming',
                                         '--- method brainstorming ---'),
                     *self.workflow_call('original','cat /private/skills/brainstorming/SKILL.md',''))
        flow=json.loads(cli(OBS,'--skill-names',log,cwd=self.project).stdout)['workflow']
        method,skill=flow['skills']
        self.assertEqual(method['name'],skill['name'])
        self.assertEqual(method['qualified_name'],'dk:method:brainstorming')
        self.assertEqual(method['origin'],'superpowers')
        self.assertEqual(skill['qualified_name'],'skill:brainstorming')
        self.assertNotIn('origin',skill)
        self.assertEqual((method['count'],skill['count']),(1,1))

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
        self.assertEqual(flow['skills'][0]['segment_counts'],{'1':1})
        self.assertEqual(flow['skills'][2]['statuses'],dict(failed=1))
        self.assertEqual(flow['skills'][3]['statuses'],dict(pending=1))
        self.assertEqual(flow['skills'][2]['qualified_name'],'dk:principle:boundary')
        self.assertEqual(flow['skills'][3]['qualified_name'],'dk:native:automate-me')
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
