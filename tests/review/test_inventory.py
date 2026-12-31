from tests.support import KitCase


class ReviewInventoryTests(KitCase):
    def test_27_review_coverage(self):
        git=self.review_repo()
        (self.project/'a').write_bytes(b'changed\nmiddle\nend\n')
        git('commit','-am','two blocks')
        options=['--target','base','--spec','a','--requirement','R1']
        scope=self.scope('collect',*options)
        items=scope['items']
        self.assertEqual([i['kind'] for i in items],['text','block','block','requirement'])
        keys=[i['id'] for i in items]
        candidate=scope['candidate']
        receipt=dict(unit='one',candidate=candidate,ids=keys[:],standards='rule',specification='R1',
                     status='reviewed',evidence='a:1-3')
        report=dict(candidate=candidate,blockers=[],assignments=[dict(unit='one',ids=keys)],receipts=[receipt])
        self.assertTrue(self.scope('verify',*options,data=report)['records_complete'])
        receipt['ids'].pop(1)
        self.assertEqual(self.scope('verify',*options,data=report,code=1)['missing'],[keys[1]])
        receipt['ids'].append(keys[0])
        self.scope('verify',*options,data=report,code=1)
        receipt['ids']=keys
        receipt['status']='alternative'
        self.scope('verify',*options,data=report,code=1)
        receipt.update(reason='generated',candidate='stale')
        self.scope('verify',*options,data=report,code=1)
        receipt['candidate']=candidate
        (self.project/'a').write_bytes(b'new spec')
        self.scope('verify',*options,data=report,code=1)
        self.assertIn('spec',self.scope('delta',*options,data=scope)['changed_fields'])
        git('commit','-am','more')
        self.assertTrue(self.scope('delta',*options,data=scope)['commit_delta'])
        self.scope('verify',*options,data=report,code=1)

    def test_28_review_history(self):
        git=self.review_repo()
        git('mv','old\tname','new\nname')
        git('rm','delete')
        (self.project/'hidden').write_bytes(b'temporary')
        (self.project/'binary').write_bytes(b'\0non-text')
        git('add','.')
        git('commit','-m','intermediate')
        git('rm','hidden')
        git('commit','-m','final')
        scope=self.scope('collect','--target','base','--source','NEW')
        items=scope['items']
        self.assertEqual(sum(i['kind']=='history' for i in items),2)
        self.assertNotIn('hidden',str(items))
        self.assertTrue(any(i.get('status')=='R100' and i['path']=='new\nname' for i in items))
        self.assertTrue(any(i.get('status')=='D' for i in items))
        self.assertTrue(any(i['kind']=='binary' for i in items))
        self.assertEqual(sum(i['kind']=='history' for i in self.scope('collect','--target','base',
                         '--source','HEAD~1')['items']),1)
        self.scope('collect','--target','absent',code=1)
        self.scope('collect','--target','base','--source','missing',code=1)

    def test_review_combined_candidate(self):
        git=self.review_repo()
        a=self.project/'a'
        original=a.read_bytes()
        a.write_bytes(b'committed')
        git('add','a')
        git('commit','-m','change')
        a.write_bytes(b'staged')
        git('add','a')
        a.write_bytes(original)
        (self.project/'transient').write_bytes(b'staged only')
        git('add','transient')
        (self.project/'transient').unlink()
        (self.project/'new').write_bytes(b'new')
        (self.project/'AGENTS.md').write_text('local rules')
        opts=['--target','base','--worktree']
        before=git('status','--porcelain')
        scope=self.scope('collect',*opts)
        self.assertEqual({(i['layer'],i['path']) for i in scope['items'] if 'layer' in i},
                         {('net','new'),('net','AGENTS.md')})
        self.assertTrue(scope['meta']['rules']['AGENTS.md']['required'])
        self.assertTrue(self.scope('prepare',*opts)['basis']['worktree'])
        self.assertEqual(before,git('status','--porcelain'))
        pr=self.scope()
        self.assertEqual(pr['items'][0]['path'],'a')
        git('add','a')
        self.assertEqual(scope,self.scope('collect',*opts))
        a.write_bytes(b'final')
        net=self.scope('collect',*opts)
        files=[i for i in net['items'] if i.get('path')=='a']
        self.assertEqual(len(files),1)
        self.assertEqual(files[0]['before'],pr['items'][0]['before'])
        self.assertEqual(files[0]['after'][1],git('hash-object','a').decode().strip())
        a.write_bytes(original)
        (self.project/'new').write_bytes(b'changed')
        self.assertTrue(self.scope('delta',*opts,data=scope)['added'])
        self.assertEqual(pr,self.scope())
        self.scope('collect',*opts,'--source','NEW',code=1)
        self.scope('collect','--target','','--worktree',code=1)
        self.scope('compat',*opts,code=1)
        git('update-index','--skip-worktree','a')
        self.scope('collect',*opts,code=1)

    def test_net_nested_repository(self):
        git=self.review_repo()
        git('init','-b','main','inner')
        (self.project/'inner'/'file').write_text('nested')
        self.scope('collect','--target','base','--worktree',code=1)

    def test_target_impact(self):
        git=self.review_repo()
        base=git('rev-parse','base').decode().strip()
        opts=['--target','base','--worktree']
        (self.project/'a').write_text('topic')
        (self.project/'delete').unlink()
        git('commit','-am','feature')
        old=self.scope('collect',*opts)
        req=self.prior(old)
        self.assertEqual(self.scope('prepare',*opts)['target_impact']['freshness'],'unverified')
        self.assertFalse(self.scope('reuse','--target','base',data=req)['needs_review'])
        git('checkout','base')
        (self.project/'a').write_text('target')
        (self.project/'consumer').write_text('added')
        git('add','.')
        git('commit','-m','target')
        git('checkout','topic')
        tip=git('rev-parse','base').decode().strip()
        impact=self.scope('prepare',*opts,'--remote-tip',tip)['target_impact']
        self.assertEqual(impact,dict(paths=['a','consumer'],overlap=['a'],freshness='match'))
        self.assertEqual(self.scope('prepare',*opts,'--remote-tip',base)['target_impact']['freshness'],'mismatch')
        self.scope('prepare',*opts,'--remote-tip','short',code=1)
        self.assertEqual(self.scope('delta',*opts,data=old)['target_overlap'],['a'])
        reuse=self.scope('reuse',*opts,data=req)
        self.assertEqual(len(reuse['needs_review']),2)
        self.assertEqual(len(reuse['needs_confirmation']),2)
        self.assertNotIn('consumer',[i.get('path') for i in self.scope('collect',*opts)['items']])

    def test_29_review_workspace(self):
        git=self.review_repo()
        (self.project/'a').write_bytes(b'staged')
        git('add','a')
        (self.project/'a').write_bytes(b'working')
        (self.project/'untracked').write_bytes(b'untracked')
        (self.project/'link').symlink_to('missing')
        before=git('status','--porcelain')
        scope=self.scope('collect','--worktree')
        self.assertEqual(before,git('status','--porcelain'))
        self.assertEqual({(i['layer'],i['path']) for i in scope['items'] if 'layer' in i},
                         {('index','a'),('worktree','a'),('worktree','untracked'),('worktree','link')})
        self.assertFalse(self.scope()['items'])
        (self.project/'untracked').write_bytes(b'updated')
        delta=self.scope('delta','--worktree',data=scope)
        self.assertTrue(delta['added'] and delta['removed'])
        self.scope('delta','--target','base',data=scope,code=1)

    def test_30_review_boundaries(self):
        git=self.review_repo()
        for field in ['--source','--requirement']:
            self.scope('collect','--target','base',field,'',code=1)
        (self.project/'linked').symlink_to('a')
        self.scope('collect','--target','base','--spec','linked',code=1)
        external=self.base/'outside'
        external.write_text('outside')
        self.scope('collect','--target','base','--spec',str(external),code=1)
        from lib.validation import digest
        previous=self.scope()
        previous.pop('candidate')
        previous['meta']['head']='HEAD'
        previous['candidate']=digest(dict(meta=previous['meta'],items=previous['items']))
        self.scope('delta','--target','base',data=previous,code=1)
        (self.project/'new').write_bytes(b'')
        git('add','-N','new')
        self.assertTrue(any(i.get('path')=='new' for i in self.scope('collect','--worktree')['items']))
        (self.project/'repeat').write_bytes(b'a\n'*500)
        git('add','repeat')
        git('commit','-m','repeated lines')
        git('branch','second')
        (self.project/'repeat').write_bytes(b'x\n'+b'a\n'*499+b'end\n')
        git('commit','-am','distant edits')
        items=self.scope('collect','--target','second')['items']
        self.assertGreaterEqual(sum(i['kind']=='block' for i in items),2)

    def test_31_review_fanout(self):
        git=self.review_repo()
        for i in range(100):
            (self.project/str(i)).write_bytes(b'')
        git('add','.')
        git('commit','-m','batch')
        scope=self.scope()
        keys=[i['id'] for i in scope['items']]
        self.assertEqual(len(keys),100)
        assigned=[dict(unit='A',ids=keys[:99]),dict(unit='B',ids=keys[99:])]
        candidate=scope['candidate']
        report=dict(candidate=candidate,blockers=[],assignments=assigned,receipts=[
            dict(**assigned[0],candidate=candidate,status='reviewed',standards='policy',
                 specification='empty files',evidence='batch A')])
        self.assertEqual(self.scope('verify',data=report,code=1)['missing'],keys[99:])
        assigned[1]['ids']=keys[:1]
        self.scope('verify',data=report,code=1)
        git('checkout','-b','other')
        self.assertNotEqual(self.scope()['candidate'],candidate)
