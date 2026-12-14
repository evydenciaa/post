import importlib.util, tempfile, unittest, sys
from pathlib import Path
from datetime import datetime, timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
spec=importlib.util.spec_from_file_location("post",Path(__file__).resolve().parents[1]/"tools"/"post.py")
post=importlib.util.module_from_spec(spec)
spec.loader.exec_module(post)
class TestPost(unittest.TestCase):
    def test_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a"; p.write_bytes(b"abc")
            self.assertEqual(post.digest(p),"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    def test_no_approval(self):
        with self.assertRaises(ValueError): post.validate({})
    def test_naive_date(self):
        with self.assertRaises(ValueError): post.aware("2030-01-01T12:00:00")
    def test_empty_plan(self):
        with self.assertRaises(ValueError): post.validate({"approved_by":"test","approved_at":"2020-01-01T00:00:00Z","items":[]})
    def test_item_key_and_backslash_rejection(self):
        sample={"integration_id":"acc1","platform":"instagram","format":"photo","caption":"Natal","scheduled_at":"2030-12-20T18:00:00-03:00","settings":{"post_type":"post"},"media":[{"path":"workspace\\inbox\\a.jpg","sha256":"a"*64,"consent_confirmed":True}]}
        with self.assertRaisesRegex(ValueError,"forward slashes"):
            post.validate({"approved_by":"test","approved_at":"2020-01-01T00:00:00Z","items":[sample]})
    def test_validate_respects_live_schemas(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            work = root / "workspace"
            (work / "inbox").mkdir(parents=True)
            img = work / "inbox" / "a.jpg"
            img.write_bytes(b"img")
            plan = {"approved_by":"test","approved_at":"2020-01-01T00:00:00Z","items":[{
                "integration_id":"acc1","platform":"instagram","format":"photo","caption":"12345",
                "scheduled_at":"2030-12-20T18:00:00-03:00","settings":{"post_type":"post"},
                "media":[{"path":"workspace/inbox/a.jpg","sha256":post.digest(img),"consent_confirmed":True}]
            }]}
            with patch_paths(root, work):
                self.assertEqual(post.validate(plan, schemas={"instagram":{"maxLength":5}}), [post.item_key(plan["items"][0])])
                with self.assertRaises(ValueError):
                    post.validate(plan, schemas={"instagram":{"maxLength":4}})
def patch_paths(root, work):
    from unittest.mock import patch
    class _Ctx:
        def __enter__(self):
            self._p1 = patch.object(post, "ROOT", root); self._p2 = patch.object(post, "WORK", work)
            self._p1.__enter__(); self._p2.__enter__()
        def __exit__(self, *args):
            self._p2.__exit__(*args); self._p1.__exit__(*args)
    return _Ctx()
if __name__=="__main__": unittest.main()
