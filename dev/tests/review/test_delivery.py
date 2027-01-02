import json

from tests.support import KitCase, MODE, ROOT, cli


class DeliveryTests(KitCase):
    def setUp(self):
        super().setUp()
        self.git = self.review_repo()
        self.git('remote', 'add', 'origin', 'https://private@example.invalid/team/repo')
        self.git('update-ref', 'refs/remotes/origin/base', 'HEAD')
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/base')

    def plan(self, command, *args, fail=False):
        result = cli(ROOT/'tools/review_scope.py', 'project', '--delivery', command, *args,
                     cwd=self.project, fail=fail)
        self.assertNotIn(b'private@', result.stdout + result.stderr)
        if not fail:
            return json.loads(result.stdout)

    def test_chain_and_default(self):
        (self.project/'a').write_text('edited')
        before = self.git('status','--porcelain')
        for command in ('commit push  pr', 'commit-push pr', 'commit pr', 'pr'):
            report = self.plan(command)
            self.assertEqual(report['unstaged'], ['a'])
            plan = report['delivery']
            self.assertEqual(plan['steps'], ['commit','push','pr'])
            self.assertEqual(plan['target'], 'base')
            self.assertEqual(plan['target_source'], 'remote_head_cache')
            self.assertEqual(plan['destination'], 'topic')
            self.assertEqual(plan['blockers'], [])
            self.assertIsNone(plan['published'])
        self.assertEqual(before, self.git('status','--porcelain'))
        self.assertEqual(self.plan('push pr')['delivery']['steps'], ['push','pr'])
        self.assertEqual(self.plan('commit')['delivery']['steps'], ['commit'])
        self.assertEqual(self.plan('push')['delivery']['steps'], ['push'])
        self.assertEqual(self.plan('commit push')['delivery'],self.plan('commit-push')['delivery'])

    def test_target_is_not_upstream(self):
        self.git('update-ref','refs/remotes/origin/topic','HEAD')
        self.git('branch','--set-upstream-to=origin/topic')
        self.git('commit','--allow-empty','-m','ahead')
        self.git('config','deliverykit.baseBranch','develop')
        plan = self.plan('pr')['delivery']
        self.assertEqual(plan['target'], 'develop')
        self.assertEqual(plan['ahead'],1)
        self.assertEqual(plan['behind'],0)
        self.assertEqual(self.plan('commit push pr release/v2')['delivery']['target'],'release/v2')
        self.assertEqual(self.plan('pr','--base-branch','integration')['delivery']['target'],'integration')
        self.assertIn('same_branch',self.plan('pr topic')['delivery']['blockers'])
        self.assertIn('destination_mismatch',self.plan('commit push base')['delivery']['blockers'])

    def test_no_implicit_direct_push(self):
        self.git('checkout','base')
        for command in ('push','commit push','commit-push'):
            self.assertIn('explicit_destination_required',self.plan(command)['delivery']['blockers'])
        for command in ('push base','commit-push base','commit push base'):
            self.assertEqual(self.plan(command)['delivery']['blockers'],[])
        self.assertIn('same_branch',self.plan('commit push pr')['delivery']['blockers'])
        self.assertIn('explicit_destination_required',self.plan('pr next')['delivery']['blockers'])

    def test_tag_does_not_disguise_base(self):
        self.git('tag','base','HEAD')
        self.git('checkout','base')
        report = self.plan('push')
        self.assertEqual(report['branch'],'base')
        scope = self.scope('collect','--target','refs/heads/topic','--worktree')
        self.assertEqual(scope['meta']['branch'], report['branch'])
        self.assertTrue(self.scope('staged',data=scope)['matches'])
        self.assertIn('explicit_destination_required',report['delivery']['blockers'])

    def test_direct_push_reviews_destination_tip(self):
        self.git('config','deliverykit.baseBranch','develop')
        self.git('checkout','base')
        plan = self.plan('commit-push base')['delivery']
        self.assertEqual(plan['base'],'develop')
        self.assertEqual(plan['target'],'base')
        self.assertEqual(plan['target_tip'],plan['published'])
        self.assertEqual(plan['blockers'],[])

    def test_verified_default_replaces_stale_cache(self):
        self.git('checkout','base')
        plan = self.plan('commit push pr','--remote-head','next')['delivery']
        self.assertEqual(plan['target'],'next')
        self.assertEqual(plan['blockers'],[])
        self.git('config','deliverykit.baseBranch','develop')
        plan = self.plan('pr','--remote-head','next')['delivery']
        self.assertEqual(plan['target'],'develop')
        self.assertEqual(plan['remote_head'],'next')
        self.assertEqual(plan['blockers'],[])
        self.assertIn('explicit_destination_required',
                      self.plan('pr','--remote-head','base')['delivery']['blockers'])

    def test_explicit_pr_target_does_not_authorize_source(self):
        self.git('symbolic-ref','--delete','refs/remotes/origin/HEAD')
        plan = self.plan('pr develop')['delivery']
        self.assertIn('base_unknown',plan['blockers'])
        self.git('config','deliverykit.baseBranch','develop')
        self.assertIn('remote_head_unknown',self.plan('pr')['delivery']['blockers'])
        self.assertIn('explicit_destination_required',
                      self.plan('pr develop','--remote-head','topic')['delivery']['blockers'])
        self.assertEqual(self.plan('pr develop','--remote-head','main')['delivery']['blockers'],[])

    def test_unborn_head(self):
        self.git('checkout','--orphan','initial')
        for command in ('commit','push','commit push pr'):
            self.assertIn('missing_head',self.plan(command)['delivery']['blockers'])

    def test_single_instruction_only(self):
        for option,first,last in (('--delivery','commit','push topic'),('--remote','fork','origin'),
                                  ('--base-branch','base','next'),('--remote-head','base','next')):
            with self.subTest(option=option):
                args = [] if option=='--delivery' else [option,first]
                self.plan('commit' if not args else 'pr',*args,option,last,fail=True)

    def test_remote_ahead(self):
        self.git('checkout','base')
        self.git('commit','--allow-empty','-m','remote progress')
        self.git('update-ref','refs/remotes/origin/topic','HEAD')
        self.git('checkout','topic')
        plan = self.plan('commit push pr')['delivery']
        self.assertEqual(plan['behind'],1)
        self.assertIn('not_fast_forward',plan['blockers'])

    def test_missing_and_ambiguous_context(self):
        self.git('symbolic-ref','--delete','refs/remotes/origin/HEAD')
        self.assertIn('base_unknown',self.plan('pr')['delivery']['blockers'])
        self.assertEqual(self.plan('pr develop')['delivery']['target'],'develop')
        self.git('remote','add','fork','https://example.invalid/fork')
        self.assertIn('remote_unknown',self.plan('push')['delivery']['blockers'])
        self.assertEqual(self.plan('pr','--remote','fork','--base-branch','base')['delivery']['remote'],'fork')
        self.git('checkout','--detach')
        self.assertIn('detached_head',self.plan('commit push pr')['delivery']['blockers'])

    def test_reject_partial_matches(self):
        for text in ('', 'push push', 'pr push', 'push commit', 'commit main', 'commit-push push',
                     'pr main extra','pr --all','pr main?', 'pr main;echo', 'pr HEAD', 'pr refs/heads/x',
                     'push -f', 'commit && push', 'commit\npush', 'pr ../x', 'commit push pr pr',
                     'please commit push', 'commit push pr 是什么？', 'commit push pr --merge'):
            with self.subTest(text=text):
                self.plan(text,fail=True)
        for args in (('--root-only',),('--merge-target','base'),('--worktree',)):
            self.plan('pr',*args,fail=True)

    def test_routing(self):
        for file in ('SKILL.md','gates.md','playbooks/delivery.md'):
            body=(MODE/file).read_text()
            self.assertIn('commit-push',body)
            self.assertIn('commit push pr',body)
        self.assertIn('project --delivery',(MODE/'playbooks/delivery.md').read_text())
