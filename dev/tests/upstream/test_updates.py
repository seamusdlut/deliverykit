import copy
from unittest.mock import patch
import upstream as u
from scripts import update_upstream as update
from tests.support import KitCase, LOCK


class UpstreamUpdatesTests(KitCase):
    def test_13_promotion(self):
        active=u.load()
        raw=u.LOCK.read_bytes()
        candidate=copy.deepcopy(active)
        candidate['promotion']=dict(base='stale',source='pstack',ref='main')
        path=self.base/'candidate'
        def attempt():
            payload=update.encode(candidate)
            path.write_bytes(payload)
            with self.assertRaises(ValueError):
                update.activate(path,u.digest(payload))
        attempt()
        candidate['promotion']['base']=u.snapshot()
        expected=copy.deepcopy(candidate)
        candidate['sources']['superpowers']['commit']='0'*40
        with patch.object(update,'build',return_value=expected):
            attempt()
        self.assertEqual(raw,u.LOCK.read_bytes())
        prior_ref = '1'*40  # synthetic lock for atomic replacement, never used to access Git
        # Exercise the real atomic write and inverse in a temporary workspace.
        with patch.object(u, 'ROOT', self.project), patch.object(u, 'LOCK', self.project/'upstream.lock'):
            u.LOCK.write_bytes(raw)
            original = u.snapshot()
            changed = copy.deepcopy(active)
            changed['sources']['pstack']['commit'] = prior_ref
            backup = update.replace_lock(update.encode(changed), original)
            self.assertEqual(u.load(),changed)
            self.assertEqual(backup.read_bytes(),raw)
            with self.assertRaises(ValueError):
                update.replace_lock(raw,original)
            update.replace_lock(backup.read_bytes(),u.snapshot())
            self.assertEqual(u.snapshot(),original)
        if LOCK!=u.LOCK:
            data=u.load(LOCK)
            meta=data['promotion']
            self.assertEqual(meta['base'],u.snapshot())
            self.assertEqual(data,update.build(meta['source'],meta['ref']))
