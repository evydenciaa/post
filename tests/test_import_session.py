import io,json,sys,tempfile,unittest,shutil,subprocess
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
    def photo(self,name,icc=True,color=(90,130,180)):
        p=self.folder/name
        im=Image.new("RGB",(250,178),color)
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
        self.assertTrue(item["consent_confirmed"])
        self.assertEqual(m["consent_basis"],"standing_operator_authorization")
        self.assertIsNone(m["cover_image_id"])
        self.assertNotIn("Private Customer",json.dumps(m))
        self.assertEqual(item["source_sha256"],s.sha(original))
        with Image.open(self.root/item["path"]) as out:
            self.assertEqual(out.size,(250,178))
            self.assertEqual(len(out.getexif()),0)
            self.assertTrue(out.info.get("icc_profile"))
        self.assertEqual(s.prepare(self.folder,self.root),r)
        unconfirmed=s.prepare(self.folder,self.root,consent_confirmed=False)
        self.assertFalse(unconfirmed["consent_confirmed"])
    def test_duplicate(self):
        p=self.photo("a.jpg");(self.folder/"b.jpg").write_bytes(p.read_bytes())
        (self.folder/"c.png").touch()
        result=s.prepare(self.folder,self.root)
        self.assertEqual((result["file_count"],result["count"],result["duplicate_count"],result["warnings"]),(3,1,1,1))

    def test_clean_jpegs_are_staged_byte_for_byte(self):
        for progressive in (False, True):
            path = self.folder / f"clean-{progressive}.jpg"
            Image.new("RGB", (250, 178)).save(path, icc_profile=self.profile, progressive=progressive)
        result = s.prepare(self.folder, self.root)
        manifest = json.loads((self.root / result["manifest"]).read_text())
        self.assertEqual(manifest["count"], 2)
        for item, original in zip(manifest["items"], sorted(self.folder.iterdir())):
            self.assertFalse(item["reencoded"])
            self.assertEqual(item["sha256"], item["source_sha256"])
            self.assertEqual((self.root / item["path"]).read_bytes(), original.read_bytes())

    def test_private_bytes_after_image_require_clean_copy(self):
        out = io.BytesIO()
        Image.new("RGB", (250, 178)).save(out, format="JPEG", icc_profile=self.profile)
        for raw in (out.getvalue() + b"private-tail", out.getvalue()[:-2] + b"\xff\xfe\x00\x0eprivate-note\xff\xd9"):
            with self.subTest(raw=raw[-18:]):
                cleaned, _, meta = s.inspect_photo(raw)
                self.assertTrue(meta["reencoded"])
                self.assertNotIn(b"private-", cleaned)
    def test_missing_profile(self):
        self.photo("a.jpg",False)
        r=s.prepare(self.folder,self.root)
        self.assertEqual((r["count"],r["warnings"]),(0,1))
    def test_highlight_hint_marks_x_prefix_first_without_leaking_filename(self):
        self.photo("0IMG_001.jpg",color=(90,130,180))
        self.photo("0IMG_002.jpg",color=(100,130,180))
        self.photo("xIMG_003.jpg",color=(120,140,190))
        r=s.prepare(self.folder,self.root)
        manifest=json.loads((self.root/r["manifest"]).read_text())
        self.assertEqual(manifest["cover_image_id"],"F01")
        self.assertEqual(manifest["recommended_order"],["F01","F02","F03"])
        self.assertEqual([(x["image_id"],x["highlight_hint"]) for x in manifest["items"]],[("F01",True),("F02",False),("F03",False)])
        self.assertNotIn("xIMG_003",json.dumps(manifest))
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_real_video_remux(self):
        source=self.folder/"clip.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=c=red:s=320x240:r=25","-t","1","-c:v","libx264","-pix_fmt","yuv420p",str(source)],check=True,capture_output=True)
        original=source.read_bytes()
        result=s.prepare(self.folder,self.root)
        manifest=json.loads((self.root/result["manifest"]).read_text())
        self.assertEqual((result["count"],result["warnings"]),(1,0))
        item=manifest["items"][0]
        self.assertEqual(item["media_type"],"video")
        self.assertEqual((item["width"],item["height"]),(320,240))
        self.assertEqual(source.read_bytes(),original)
        self.assertFalse(item["reencoded"])
    def test_reject_wrong_folder(self):
        with self.assertRaises(ValueError):s.prepare(self.folder.parent,self.root)
if __name__=="__main__": unittest.main()
