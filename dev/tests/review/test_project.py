import json
import os
from unittest.mock import patch
import environment as env
import upstream as u
from tests.support import KitCase, ROOT, UP, MODE, LOCK, cli


class ReviewProjectTests(KitCase):
    def test_worktree_review_to_staged(self):
        git = self.review_repo()
        (self.project/'a').write_text('staged')
        git('add','a')
        (self.project/'a').write_text('final')
        previous = self.scope('collect','--worktree','--requirement','R1')
        flags = ('--target',previous['meta']['head'],'--worktree','--requirement','R1')
        reviewed = self.scope('collect', *flags)
        self.assertEqual(reviewed['meta']['requirements'],previous['meta']['requirements'])
        self.assertEqual(reviewed['meta']['base'],previous['meta']['head'])
        self.assertEqual(self.scope('staged', data=reviewed, code=1)['changed'], ['a'])
        git('add','a')
        self.assertTrue(self.scope('staged', data=reviewed)['matches'])

    def test_project_location(self):
        git = self.review_repo()
        sub = self.project/'nested dir'
        sub.mkdir()
        tool = ROOT/'tools/review_scope.py'
        (sub/'未跟踪').touch()
        (self.project/'a').write_text('stage')
        git('add','a')
        (self.project/'a').write_text('edit')
        index = self.project/'.git/index'
        before = index.read_bytes()
        info = json.loads(cli(tool,'project',cwd=sub).stdout)
        self.assertEqual(info,dict(root=str(self.project),kit=str(ROOT),branch='topic',
                                   head=git('rev-parse','HEAD').decode().strip(),staged=['a'],
                                   unstaged=['a'],untracked=['nested dir/未跟踪']))
        self.assertEqual(index.read_bytes(),before)
        self.assertEqual(cli(tool,'project','--root-only',cwd=sub).stdout.decode().strip(),str(self.project))
        cli(tool,'project',cwd=self.base,fail=True)
        git('checkout','--detach')
        self.assertIsNone(json.loads(cli(tool,'project',cwd=sub).stdout)['branch'])
        env.local_git(sub,'init','-b','fresh')
        info = json.loads(cli(tool,'project',cwd=sub).stdout)
        self.assertEqual((info['root'],info['head'],info['branch']),(str(sub),None,'fresh'))

    def test_index_review(self):
        git = self.review_repo()
        (self.project/'a').write_text('already committed')
        git('commit','-am','on branch')
        (self.project/'a').write_text('partial')
        git('add','a')
        (self.project/'a').write_text('final')
        (self.project/'delete').unlink()
        git('add','delete')
        (self.project/'delete').write_bytes(b'delete\n')
        (self.project/'new file').touch()
        git('add','-N','new file')
        info = json.loads(cli(ROOT/'tools/review_scope.py','project',cwd=self.project).stdout)
        self.assertIn('new file',info['unstaged'])
        self.assertNotIn('new file',info['staged'])
        scope = self.scope('collect','--target','base','--worktree')
        index = self.project/'.git/index'
        before = index.read_bytes()
        result = self.scope('staged',data=scope,code=1)
        self.assertEqual(result,dict(candidate=scope['candidate'],kit_snapshot=u.snapshot(),matches=False,missing=['new file'],
                                     changed=['a'],extra=['delete']))
        self.assertEqual(index.read_bytes(),before)
        git('add','.')
        (self.project/'a').write_text('after review')
        self.assertTrue(self.scope('staged',data=scope)['matches'])
        # A commit can use another index, even in this same working tree.
        alternate = self.project/'.git/other-index'
        with patch.dict(os.environ, GIT_INDEX_FILE=str(alternate)):
            self.assertIsNone(self.scope('staged',data=scope,code=1))
            failure = cli(ROOT/'tools/review_scope.py','project',cwd=self.project,fail=True)
            self.assertIn(b'GIT_INDEX_FILE',failure.stderr)
            self.assertFalse(alternate.exists())
        git('update-index','--chmod=+x','a')
        self.assertEqual(self.scope('staged',data=scope,code=1)['changed'],['a'])
        git('mv','old\tname','renamed')
        git('rm','delete')
        git('add','.')
        reviewed = self.scope('collect','--target','base','--worktree')
        self.assertTrue(self.scope('staged',data=reviewed)['matches'])
        self.scope('staged',data=self.scope(),code=1)
        self.scope('staged',data=dict(reviewed,candidate='bad'),code=1)
        git('commit','-m','advanced')
        self.scope('staged',data=reviewed,code=1)

    def test_compatibility_options(self):
        self.review_repo()
        def saved(*flags):
            return ['--options',json.dumps(self.scope('options',*flags))]
        branch = saved('--target','base','--worktree')
        self.assertEqual(self.scope('prepare',*branch,'--compat')['compatibility']['status'],'clean')
        self.scope('compat',*branch,code=1)
        self.scope('prepare',*saved('--worktree'),'--compat',code=1)
        self.assertEqual(self.scope('compat',*saved('--target','base'))['status'],'clean')

    def test_scope_options(self):
        git = self.review_repo()
        spec = self.project/'spec file.md'
        spec.write_text('R1')
        flags = ['--target','base','--worktree','--spec',spec.name,'--batch','B1',
                 '--requirement','R1','--requirement','R2','--due','R1','--later','R2=B2']
        saved = self.scope('options',*flags)
        opts = ['--options',json.dumps(saved)]
        scope = self.scope('collect',*flags)
        self.assertEqual(scope,self.scope('collect',*opts))
        for action,data in [('prepare',None),('rules',None),('delta',scope),('reuse',self.prior(scope)),
                            ('verify',self.prior(scope)['report'])]:
            self.assertEqual(self.scope(action,*flags,data=data),self.scope(action,*opts,data=data))
        self.scope('collect',*opts,'--target','base',code=1)
        saved['params'].append('--requirement=R3')
        self.scope('collect','--options',json.dumps(saved),code=1)
        git('checkout','-b','other')
        self.scope('collect',*opts,code=1)
        git('checkout','topic')
        spec.write_text('changed')
        self.scope('collect',*opts,code=1)
        spec.write_text('R1')
        git('commit','--allow-empty','-m','new HEAD')
        self.assertNotEqual(self.scope('collect',*opts)['candidate'],scope['candidate'])
        git('branch','-f','base','HEAD')
        self.scope('collect',*opts,code=1)

    def test_batch_reads(self):
        if LOCK != u.LOCK:
            return
        snap = u.snapshot()
        first = cli(UP,'method','code-quality')
        second = cli(UP,'method','review-spec')
        batch = cli(UP,'method','code-quality','review-spec','code-quality','--expect',snap)
        self.assertEqual(batch.stderr,first.stderr+second.stderr)
        self.assertEqual(batch.stdout.count(first.stdout),1)
        self.assertIn(second.stdout,batch.stdout)
        seen = cli(UP,'method','code-quality','review-spec','--seen',first.stderr.decode().strip())
        self.assertEqual(seen.stderr,second.stderr)
        self.assertNotIn(first.stdout,seen.stdout)
        self.assertFalse(cli(UP,'method','code-quality','missing',fail=True).stdout)
        self.assertFalse(cli(UP,'guide','standard','batch','--expect','old',fail=True).stdout)
        self.assertEqual(len(cli(UP,'principle','premise','质疑前提').stderr.splitlines()),1)

    def test_link_listing(self):
        import paths
        tool = ROOT/'tools/paths.py'
        link = self.base/'entry'
        link.symlink_to(ROOT/'adapters/automate-me')
        rows = json.loads(cli(tool,'--links',link/'SKILL.md',cwd=self.project).stdout)
        self.assertEqual(rows[0],dict(name='授权表',link='../../skills/delivery-mode/gates.md',
                                      path=str(MODE/'gates.md')))
        self.assertEqual(list(paths.local_links('[x](#here) [y](https://example.com) `[z](no)` [a](doc.md#x)')),
                         [('a','doc.md#x')])
        self.assertEqual(list(paths.local_links('[`review`](docs/file(1).md#part) [next](b.md)')),
                         [('review','docs/file(1).md#part'), ('next','b.md')])
        cli(tool,'--links','upstream.lock',fail=True)
        cli(tool,'--links','skills/delivery-mode/SKILL.md','a',fail=True)
