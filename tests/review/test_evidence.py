from tests.support import KitCase


class ReviewEvidenceTests(KitCase):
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
