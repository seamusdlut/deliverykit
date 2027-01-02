from tests.support import KitCase, MODE


class ReviewBatchesTests(KitCase):
    def test_single_delta(self):
        self.review_repo()
        def args(*names):
            return ['--target','base',*[arg for name in names for arg in ('--requirement',name)]]
        previous = self.scope('collect',*args('A','B'))
        for names, removed in [(('A',),['B']), ((),['A','B']), (('B','A'),[]), (('A','B','C'),[])]:
            diff = self.scope('delta',*args(*names),data=previous)
            self.assertEqual(diff['removed_requirements'],removed)
            self.assertNotIn('acceptance_changes',diff)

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
