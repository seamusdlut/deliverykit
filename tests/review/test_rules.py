import json
import subprocess
import sys
from tests.support import KitCase, ROOT


class RulesTests(KitCase):
    def test_rule_versions(self):
        git=self.review_repo()
        for name in ('AGENTS.md','AGENTS-old.md','AGENTS-same.md','policy.md'):
            (self.project/name).write_text('old')
        git('add','.')
        git('commit','-m','policy')
        git('branch','policy')
        (self.project/'AGENTS.md').write_text('weak')
        (self.project/'AGENTS-new.md').write_text('new')
        (self.project/'AGENTS-old.md').unlink()
        (self.project/'policy.md').unlink()
        args=['--target','policy','--rule','policy.md']
        for local in (True,False):
            if not local:
                git('add','.')
                git('commit','-m','policy changes')
            opts=args+(['--worktree'] if local else [])
            scope=self.scope('collect',*opts)
            rules=self.scope('rules',*opts)['rules']
            self.assertEqual(rules,scope['meta']['rules'])
            self.assertEqual({k:v['status'] for k,v in rules.items()},
                {'AGENTS.md':'changed','AGENTS-old.md':'removed','AGENTS-new.md':'added',
                 'AGENTS-same.md':'same','policy.md':'removed'})
            self.assertTrue(rules['policy.md']['baseline_sha256'])
            self.assertIsNone(rules['policy.md']['sha256'])
            draft=self.scope('draft',*opts)
            for row in draft['groups']:
                row.update(status='reviewed',standards='review',specification='R1',evidence='diff')
            draft['blockers']=[]
            for row in draft['rules'].values():
                row.update(status='full',reason='project',evidence='section 1',impact='verified replacement')
            self.assertTrue(self.scope('verify',*opts,data=draft)['records_complete'])
            draft['rules']['policy.md'].pop('impact')
            self.assertEqual(self.scope('verify',*opts,data=draft,code=1)['missing_rules'],['policy.md'])
        self.scope('collect','--worktree','--rule','typo.md',code=1)
        (self.project/'policy.md').symlink_to('a')
        self.scope('collect',*args,'--worktree',code=1)
        git('add','policy.md')
        git('commit','-m','replace policy with link')
        self.scope('rules',*args,code=1)

    def test_target_rules_and_spec(self):
        git=self.review_repo()
        file=self.project/'a'
        file.write_text('candidate')
        git('commit','-am','candidate')
        opts=['--target','base','--candidate-spec','a']
        old=self.scope('collect',*opts)
        file.write_text('uncommitted version')
        for path in ('a','./a',str(file)):
            with self.subTest(path=path):
                self.scope('options',*opts,'--spec',path,code=1)
        self.scope('collect',*opts,'--spec',str(self.project/'delete'))
        file.write_text('candidate')
        git('checkout','base')
        (self.project/'AGENTS.md').write_text('new requirements')
        git('add','.')
        git('commit','-m','target policy')
        git('checkout','topic')
        file.unlink()
        scope=self.scope('collect',*opts)
        self.assertEqual(old['meta']['candidate_spec'],scope['meta']['candidate_spec'])
        self.assertEqual(scope['meta']['rules']['AGENTS.md']['target_status'],'added')
        self.assertFalse(self.scope('reuse',*opts,data=self.prior(old))['needs_confirmation'])
        self.scope('collect',*opts,'--worktree',code=1)
        self.scope('collect',*opts,'--spec','a',code=1)

    def test_receipt_error_and_assignment_delta(self):
        self.review_repo()
        args=['--target','base','--batch','b','--requirement','R']
        old=self.scope('collect',*args,'--due','R','--constraint','C')
        diff=self.scope('delta',*args,'--later','R=c',data=old)
        self.assertEqual(diff['acceptance_changes']['R']['after'],['later','c'])
        self.assertIsNone(diff['acceptance_changes']['C']['after'])
        for data,path in [({},'candidate'),(dict(candidate=old['candidate'],assignments=[],receipts=[{}]),'receipts[0].candidate')]:
            proc=subprocess.run([sys.executable,'-IB',str(ROOT/'tools/review_scope.py'),'verify',*args,'--due','R','--constraint','C'],
                cwd=self.project,input=json.dumps(data),capture_output=True,text=True)
            self.assertIn("missing field '"+path+"'",proc.stderr)

    def test_nested_receipt_errors(self):
        self.review_repo()
        flags=['--worktree','--behavior','risk=local']
        scope=self.scope('collect',*flags)
        key=scope['items'][0]['id']
        draft=self.scope('draft',*flags)
        row=draft['groups'][0]
        row.update(status='alternative',standards='S',specification='R',evidence='E')
        draft['behaviors'][key]=dict(status='static',evidence='path')
        for expected in ('groups[0].reason',f'behaviors.{key}.counterexample'):
            result=subprocess.run([sys.executable,'-IB',str(ROOT/'tools/review_scope.py'),'verify',*flags],
                cwd=self.project,input=json.dumps(draft),text=True,capture_output=True)
            self.assertIn(f"missing field '{expected}'",result.stderr)
            row['reason']='alternate evidence'
