import sys,tempfile,unittest,io
from pathlib import Path
from datetime import datetime,timezone
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import discover_sessions as ds
import visual_history as vh
class AuditTests(unittest.TestCase):
    def test_only_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            month=Path(tmp)/"DEZEMBRO"; day=month/"11 12 2026"
            for name in ("a","b","c"):
                (day/name/"BAIXA").mkdir(parents=True)
            (day/"a"/"BAIXA"/"post").mkdir()
            (day/"a"/"BAIXA"/"post"/"X.jpg").write_bytes(b"example")
            (day/"b"/"BAIXA"/"post").mkdir()
            (day/"c"/"raw.jpg").write_bytes(b"not authorized")
            result=ds.discover(month)
            self.assertEqual((result["sessions_found"],result["without_post"],result["empty_post"]),(1,1,1))
    def test_visual_candidate_not_automatic(self):
        im=Image.new("RGB",(300,200),"white")
        ImageDraw.Draw(im).rectangle((30,60,120,160),fill="red")
        def raw(im,quality):
            b=io.BytesIO();im.save(b,format="JPEG",quality=quality);return b.getvalue()
        original=raw(im,95); a,_=vh.fingerprint(original)
        b,_=vh.fingerprint(original)
        self.assertEqual(vh.compare(a,b),"EXACT")
        c,_=vh.fingerprint(raw(im.resize((150,100)),80))
        self.assertNotEqual(vh.compare(a,c),"EXACT")
    def test_account_isolation_and_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=vh.connect(Path(tmp)/"v.sqlite")
            now=datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO audit_results VALUES(?,?,?,?,?,?,?)",("s","ig1","session","hash","PUBLISHED_MATCHED",now,"[]"));db.commit()
            self.assertEqual(vh.state(db,"s","ig1","session","new"),"PUBLISHED_MATCHED")
            self.assertEqual(vh.state(db,"s","ig2","session","hash"),"AUDIT_INCOMPLETE")
            db.close()
    def test_history_partial_export_not_negative(self):
        import history_import as hi
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); folder=root/"export";folder.mkdir()
            Image.new("RGB",(50,50),"red").save(folder/"one.jpg")
            db=vh.connect(root/"v.sqlite")
            manifest={"scope":"s","account":"a","verified_by":"operator","source":"test","platform":"tiktok","since":"2026-10-01T03:00:00Z","through":datetime.now(timezone.utc).isoformat(),"complete":True,"all_children_reviewed":True,"video_coverage_verified":False,"items":[{"post_id":"p","child_id":"c","published":"2026-12-01T10:00:00Z","permalink":"https://www.tiktok.com/@test/video/1","path":"one.jpg"}]}
            self.assertFalse(hi.run(db,manifest,folder,root)["complete"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history_images").fetchone()[0],1)
            db.close()
if __name__=="__main__":unittest.main()
