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
if __name__=="__main__": unittest.main()
