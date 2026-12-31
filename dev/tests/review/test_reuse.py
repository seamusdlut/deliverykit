from tests.support import KitCase


class ReviewReuseTests(KitCase):
    def test_32_local_reuse(self):
        git=self.review_repo()
        a=self.project/'a'
        a.write_text('A\nmiddle\nB\n')
        git('commit','-am','two changes')
        old=self.scope()
        req=self.prior(old)
        self.assertTrue(self.scope('verify',data=req['report'])['records_complete'])
        a.write_text('C\nD\nmiddle\nB\n')
        git('commit','-am','fix first and shift second')
        result=self.scope('reuse',data=req)
        self.assertEqual(len(result['needs_review']),2)
        self.assertEqual(len(result['missing']),3)
        self.assertEqual(list(result['needs_confirmation'].values()),[old['items'][2]['id']])
        req['confirm']=[self.confirmation(req,result)]
        draft=self.scope('reuse',data=req)['draft']
        self.assertEqual(self.scope('verify',data=draft,code=1)['missing'],result['needs_review'])
        self.assertEqual(draft['receipts'][0]['origin']['candidate'],old['candidate'])
        req['confirm'][0]['ids']=result['needs_review']
        self.scope('reuse',data=req,code=1)
        req.pop('confirm')
        req['report']['single']['ids'].pop()
        self.assertFalse(self.scope('reuse',data=req)['needs_confirmation'])

    def test_33_review_handoff(self):
        git=self.review_repo()
        (self.project/'a').write_text('change')
        git('commit','-am','feature')
        opts=['--target','base','--spec','a','--requirement','R1']
        req=self.prior(self.scope('collect',*opts))
        g3=opts+['--source','NEW']
        result=self.scope('reuse',*g3,data=req)
        self.assertEqual(len(result['needs_review']),1)
        req['confirm']=[self.confirmation(req,result)]
        confirmed=self.scope('reuse',*g3,data=req)
        self.assertEqual(confirmed['missing'],result['needs_review'])
        draft=confirmed['draft']
        self.scope('verify',*g3,data=draft,code=1)
        history=dict(unit='history',ids=confirmed['missing'])
        draft['blockers']=[]
        draft['assignments'].append(history)
        draft['receipts'].append(dict(**history,candidate=draft['candidate'],status='reviewed',
                                      standards='G3',specification='R1',evidence='feature commit'))
        self.assertTrue(self.scope('verify',*g3,data=draft)['records_complete'])
        req['confirm'][0]['reason']=' '
        self.scope('reuse',*g3,data=req,code=1)
        req['confirm']=[self.confirmation(req,result)]
        (self.project/'a').write_text('different spec')
        self.scope('reuse',*g3,data=req,code=1)
        req.pop('confirm')
        changed=self.scope('reuse',*g3,data=req)
        self.assertIn('spec',changed['changed_fields'])
        self.assertFalse(changed['draft']['receipts'])
        req['confirm']=[dict(self.confirmation(req,changed),changed_fields=[])]
        self.scope('reuse',*g3,data=req,code=1)
        git('restore','a')
        git('checkout','base')
        (self.project/'consumer').write_text('new call')
        git('add','consumer')
        git('commit','-m','new consumer')
        git('checkout','topic')
        delta=self.scope('delta',*opts,data=req['previous'])
        self.assertEqual(delta['target_delta'][0]['path'],'consumer')
        self.assertFalse(delta['added'])

    def test_34_ambiguous_blocks(self):
        git=self.review_repo()
        a=self.project/'a'
        a.write_text('x\none\nx\ntwo\ny\n')
        git('commit','-am','baseline')
        git('branch','ref')
        a.write_text('z\none\nz\ntwo\ny\n')
        git('commit','-am','identical edits')
        req=self.prior(self.scope('collect','--target','ref'))
        a.write_text('z\none\nz\ntwo\nupdated\n')
        git('commit','-am','new edit')
        r=self.scope('reuse','--target','ref',data=req)
        self.assertFalse(r['needs_confirmation'])
        self.assertTrue(r['removed'])
