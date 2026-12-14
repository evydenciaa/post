import io,json,sys,tempfile,unittest
from pathlib import Path
from PIL import Image,ImageCms
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import import_session as s
class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.folder=self.root/"source"/"Private Customer 000"/"BAIXA"/"post"
        self.folder.mkdir(parents=True)
        self.profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    def photo(self,name,icc=True):
        p=self.folder/name
        im=Image.new("RGB",(250,178),(90,130,180))
        exif=Image.Exif();exif[271]="Example private metadata"
        kw={"icc_profile":self.profile} if icc else {}
        im.save(p,exif=exif,**kw)
        return p
    def test_import_preserves_source_and_dimensions(self):
        p=self.photo("prefix 001.jpg"); original=p.read_bytes()
        r=s.prepare(self.folder,self.root)
        self.assertEqual(r["count"],1)
        self.assertEqual(p.read_bytes(),original)
        m=json.loads((self.root/r["manifest"]).read_text())
        item=m["items"][0]
        self.assertFalse(item["consent_confirmed"])
        self.assertNotIn("Private Customer",json.dumps(m))
        self.assertEqual(item["source_sha256"],s.sha(original))
        with Image.open(self.root/item["path"]) as out:
            self.assertEqual(out.size,(250,178))
            self.assertEqual(len(out.getexif()),0)
            self.assertTrue(out.info.get("icc_profile"))
        self.assertEqual(s.prepare(self.folder,self.root),r)
    def test_duplicate(self):
        p=self.photo("a.jpg");(self.folder/"b.jpg").write_bytes(p.read_bytes())
        self.assertEqual(s.prepare(self.folder,self.root)["count"],1)
    def test_missing_profile(self):
        self.photo("a.jpg",False)
        r=s.prepare(self.folder,self.root)
        self.assertEqual((r["count"],r["warnings"]),(0,1))
    def test_reject_wrong_folder(self):
        with self.assertRaises(ValueError):s.prepare(self.folder.parent,self.root)
if __name__=="__main__": unittest.main()
