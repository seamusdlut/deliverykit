import json
import subprocess
import sys
from tests.support import KitCase, ROOT, MODE


class ReviewCompatibilityTests(KitCase):
    def test_59_compatibility(self):
        git=self.review_repo()
        (self.project/'a').write_text('feature\n')
        git('commit','-am','feature')
        git('checkout','base')
        (self.project/'other').write_text('independent')
        git('add','.')
        git('commit','-m','target')
        git('checkout','topic')
        def state():
            return (git('show-ref'),git('ls-files','--stage'),git('status','--porcelain'),
                    sorted(p.relative_to(self.project) for p in (self.project/'.git/objects').rglob('*')))
        before=state()
        result=self.scope('compat')
        self.assertEqual(result['status'],'clean')
        self.assertEqual(result['head'],git('rev-parse','HEAD').decode().strip())
        self.assertEqual(before,state())
        git('checkout','base')
        (self.project/'a').write_text('target\n')
        git('commit','-am','conflict')
        git('checkout','topic')
        (self.project/'a').write_text('unsaved')
        before=state()
        result=self.scope('compat',code=1)
        self.assertEqual(result['status'],'conflict')
        self.assertIn('a',result['paths'])
        self.assertEqual(before,state())
        self.assertEqual((self.project/'a').read_text(),'unsaved')
        git('config','merge.custom.driver','false')
        self.assertEqual(self.scope('compat',code=2)['status'],'unverified')
        self.scope('compat','--worktree',code=1)

    def test_60_review_ownership(self):
        gates=(MODE/'gates.md').read_text()
        for phrase in ('项目外','临时回归测试','不连接数据库','清理','只看静态代码'):
            self.assertIn(phrase,gates)
        self.assertNotIn('不授权另写脚本',(MODE/'standards/frontend/verification.md').read_text())
        code=(MODE/'playbooks/review-code.md').read_text()
        for phrase in ('compat','evidence_gaps','工程检查','源码','impact=','risk='):
            self.assertIn(phrase,code)
        retro=(ROOT/'skills/automate-delivery/SKILL.md').read_text()
        for phrase in ('归属','项目规约','项目工具','DeliveryKit'):
            self.assertIn(phrase,retro)

    def test_61_merge_attributes(self):
        git=self.review_repo()
        (self.project/'a').write_text('ONE\nmiddle\nlast\n')
        git('commit','-am','topic')
        git('checkout','base')
        (self.project/'a').write_text('first\nmiddle\nLAST\n')
        git('commit','-am','base')
        git('checkout','topic')
        for ref,pattern in [('topic','binary'),('base','-merge'),('topic','merge=union')]:
            git('checkout',ref)
            attrs=self.project/'nested/.gitattributes'
            attrs.parent.mkdir(exist_ok=True)
            attrs.write_text('a '+pattern+'\n')
            git('add','.')
            git('commit','-m',pattern)
            git('checkout','topic')
            self.assertEqual(self.scope('compat',code=2)['status'],'unverified')
            self.assertEqual(self.scope('prepare','--target','base','--compat',code=2)
                             ['compatibility']['status'],'unverified')
            git('checkout',ref)
            git('rm','nested/.gitattributes')
            git('commit','-m','restore')
            git('checkout','topic')
        self.assertEqual(self.scope('prepare','--target','base','--compat')['compatibility']['status'],'clean')

    def test_62_local_rule_impact(self):
        git=self.review_repo()
        for d in ('api','web'):
            (self.project/d).mkdir()
            (self.project/d/'x').write_text('change')
        git('add','.')
        git('commit','-m','change')
        old=self.scope()
        req=self.prior(old)
        req['report']['single']['shared']=dict(reason='same labels',locator='test')
        (self.project/'web/AGENTS.md').write_text('web')
        git('add','.')
        git('commit','-m','local policy')
        result=self.scope('reuse',data=req)
        self.assertEqual(set(result['needs_confirmation']),{i['id'] for i in old['items'][:2]})
        req['confirm']=[self.confirmation(req,result)]
        self.assertEqual(len(self.scope('reuse',data=req)['draft']['receipts']),1)
        req.pop('confirm')
        self.assertFalse(self.scope('reuse','--target','base','--rule','web/AGENTS.md',data=req)['needs_confirmation'])
        (self.project/'AGENTS.md').write_text('global')
        git('add','.')
        git('commit','-m','root policy')
        self.assertFalse(self.scope('reuse',data=req)['needs_confirmation'])

    def test_63_signal_triage(self):
        self.review_repo()
        (self.project/'cache.ts').write_text('function refresh() {}')
        scope=self.scope('collect','--worktree')
        self.assertFalse(any(i['kind']=='behavior' for i in scope['items']))
        key=scope['items'][0]['id']
        self.assertEqual(scope['meta']['hints'][key],['refresh'])
        report=self.prior(scope)['report']
        self.assertEqual(self.scope('verify','--worktree',data=report,code=1)['missing_hints'],[key])
        report['excluded_hints']={key:'cache only, no UI consumers'}
        self.assertTrue(self.scope('verify','--worktree',data=report)['records_complete'])
        opts=['--worktree','--behavior','refresh=cache.ts']
        promoted=self.scope('collect',*opts)
        self.assertFalse(promoted['meta']['hints'])
        self.assertTrue(self.scope('summary',*opts,data=self.prior(promoted)['report'],code=1)['missing_behaviors'])

    def test_64_review_commands(self):
        git=self.review_repo()
        (self.project/'a').write_text('changed')
        git('commit','-am','change')
        scope=self.scope()
        plan=self.scope('prepare')
        self.assertEqual(plan['candidate'],scope['candidate'])
        self.assertNotIn('compatibility',plan)
        draft=self.scope('draft')
        self.assertNotIn('blockers',draft)
        self.scope('verify',data=draft,code=1)
        row=draft['groups'][0]
        row.update(status='reviewed',evidence='a:1',standards='policy',specification='R1')
        self.assertIsNone(self.scope('summary',data=draft,code=1)['blocker_count'])
        draft['blockers']=[]
        self.assertTrue(self.scope('summary',data=draft)['records_complete'])
        self.assertTrue(self.scope('reuse',data=dict(previous=scope,report=draft))['needs_confirmation'])
        draft['blockers']=[dict(item=scope['items'][0]['id'],base=scope['meta']['base'],
            case='input',baseline='before',current='now',impact='loss',counterevidence='guard excludes input',attribution='new')]
        result=self.scope('summary',data=draft,code=1)
        self.assertTrue(result['records_complete'])
        self.assertEqual(result['blocker_count'],1)
        raw=json.dumps(draft)
        for invalid in (raw[:-1]+',"blockers":[]}',raw.replace('"impact":','"impact":"other","impact":')):
            proc=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/review_scope.py'),
                                 'summary','--target','base'],cwd=self.project,
                                input=invalid.encode(),capture_output=True)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn(b'duplicate JSON key',proc.stderr)
        row['ids']=[0]
        self.scope('verify',data=draft,code=1)
        self.scope('prepare','--worktree','--compat',code=1)
        (self.project/'a').write_text('next')
        git('commit','-am','next')
        self.scope('summary',data=draft,code=1)
