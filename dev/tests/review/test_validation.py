import json
import os
from unittest.mock import patch
from tests.support import KitCase, ROOT, cli


class ValidationTests(KitCase):
    def test_review_ignore_sources(self):
        git = self.review_repo()
        config = self.base/'config'
        (config/'git').mkdir(parents=True)
        (config/'git/ignore').write_text('personal.local\na\n')
        (self.project/'.gitignore').write_text('build.out\n')
        git('add', '.gitignore')
        git('commit', '-m', 'ignore build output')
        for name in ('personal.local', 'build.out', 'new.py', 'a'):
            (self.project/name).write_text('edited')
        with patch.dict(os.environ, dict(HOME=str(self.base), XDG_CONFIG_HOME=str(config))):
            info = json.loads(cli(ROOT/'tools/review_scope.py','project',cwd=self.project).stdout)
            self.assertEqual(info['untracked'], ['new.py'])
            self.assertEqual(info['unstaged'], ['a'])
            def files():
                return {i['path'] for i in self.scope('collect', '--worktree')['items'] if 'path' in i}
            self.assertEqual(files(), {'new.py', 'a'})
            (self.base/'.gitconfig').write_text('[core]\nexcludesFile = ~/custom-ignore\n')
            (self.base/'custom-ignore').write_text('new.py\n')
            self.assertEqual(files(), {'personal.local', 'a'})
            git('config','core.excludesFile',str(config/'git/ignore'))
            self.assertEqual(files(), {'new.py', 'a'})

    def test_merge_target_summary(self):
        git = self.review_repo()
        tool = ROOT/'tools/review_scope.py'
        occupied = self.base/'other tree'
        git('worktree','add',str(occupied),'base')
        git('commit','--allow-empty','-m','one ahead')
        info = json.loads(cli(tool,'project','--merge-target','base',cwd=self.project).stdout)
        self.assertEqual(info['target'],dict(branch='base', tip=git('rev-parse','base').decode().strip(),
                                             worktree=str(occupied), ahead=1, behind=0))
        git('worktree','remove',str(occupied))
        self.assertIsNone(json.loads(cli(tool,'project','--merge-target','base',cwd=self.project).stdout)['target']['worktree'])
        cli(tool,'project','--merge-target','missing',cwd=self.project,fail=True)

    def test_validation_rejects_dirty_commit_only_scope(self):
        git = self.review_repo()
        previous = self.scope('collect', '--target', 'base')
        check = dict(candidate=previous['candidate'], result='passed', command='test a', evidence='ok')
        request = dict(previous=previous, checks=[check])
        clean = self.scope('validation', '--target', 'base', data=request)
        self.assertEqual(clean['checks'][0]['classification'], 'current')
        (self.project/'a').write_text('not committed')
        self.scope('validation', '--target', 'base', data=request, code=1)
        git('add', 'a')
        request['previous'] = self.scope('collect', '--target', 'base')
        git('restore', '--staged', '--worktree', 'a')
        self.scope('validation', '--target', 'base', data=request, code=1)

    def test_hidden_checkout_changes(self):
        git = self.review_repo()
        clean = self.scope()
        self.assertTrue(clean['clean_checkout'])
        check = dict(candidate=clean['candidate'], result='passed', command='unit', evidence='ok')
        path = self.project/'a'
        original = path.read_bytes()
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag=flag):
                git('update-index', '--'+flag, 'a')
                path.write_bytes(b'uncommitted')
                hidden = self.scope()
                self.assertEqual(hidden['candidate'], clean['candidate'])
                self.assertFalse(hidden['clean_checkout'])
                self.scope('validation', data=dict(previous=clean, checks=[check]), code=1)
                path.write_bytes(original)
                git('update-index', '--no-'+flag, 'a')
                self.scope('validation', data=dict(previous=hidden, checks=[check]), code=1)
                self.assertTrue(self.scope()['clean_checkout'])

    def test_empty_intent_to_add(self):
        git = self.review_repo()
        path = self.project/'empty'
        for tracked in (False, True):
            with self.subTest(tracked=tracked):
                if tracked:
                    path.touch()
                    git('add', 'empty')
                    git('commit', '-m', 'track empty file')
                clean = self.scope()
                self.assertTrue(clean['clean_checkout'])
                check = dict(candidate=clean['candidate'], result='passed', command='unit', evidence='ok')
                if tracked:
                    git('rm', '--cached', 'empty')
                else:
                    path.touch()
                git('add', '-N', 'empty')
                pending = self.scope()
                self.scope('validation', data=dict(previous=clean, checks=[check]), code=1)
                git('restore', '--staged', 'empty')
                if not tracked:
                    path.unlink()
                self.assertFalse(pending['clean_checkout'])
                self.scope('validation', data=dict(previous=pending, checks=[check]), code=1)
                self.assertTrue(self.scope()['clean_checkout'])

    def test_validation_directory_prefix(self):
        self.review_repo()
        previous = self.scope('collect', '--worktree')
        check = dict(candidate=previous['candidate'], result='passed', command='test', evidence='ok')
        def validate(path, code=0):
            request = dict(previous=previous, checks=[dict(check, paths=[path])])
            return self.scope('validation', '--worktree', data=request, code=code)

        (self.project/'src-old').touch()
        normalized = validate('src/')
        self.assertEqual(normalized, validate('src'))
        self.assertEqual(normalized['checks'][0]['classification'], 'prior_paths_unchanged')
        (self.project/'src').mkdir()
        (self.project/'src/module.py').touch()
        self.assertEqual(validate('src/')['checks'][0]['classification'], 'needs_rerun')
        for path in ('/', './', '/src/', '../src/', 'src//', 'src//nested/', 'src/*/', None):
            with self.subTest(path=path):
                validate(path, code=1)

    def test_validation_snapshot(self):
        self.review_repo()
        previous = self.scope('collect', '--worktree')
        def classify(paths, result='passed', code=0):
            check = dict(candidate=previous['candidate'], result=result, paths=paths,
                         command='test a', evidence='local run')
            data = self.scope('validation','--worktree',data=dict(previous=previous,checks=[check]),code=code)
            if data:
                return data['checks'][0]['classification']
        self.assertEqual(classify(['a']), 'current')
        (self.project/'another').touch()
        self.assertEqual(classify(['a']), 'prior_paths_unchanged')
        self.assertEqual(classify([]), 'needs_rerun')
        (self.project/'a').write_text('new')
        self.assertEqual(classify(['a']), 'needs_rerun')
        for result in ('blocked','failed','skipped','not_run'):
            self.assertEqual(classify(['a'],result), result)
        classify(['../outside'],code=1)
        previous['candidate']='stale'
        classify(['a'],code=1)
