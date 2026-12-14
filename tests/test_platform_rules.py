import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import platform_rules as p
def item(platform="instagram",fmt="photo",paths=("a.jpg",),caption="Natal",settings=None):
    return {"integration_id":"a","platform":platform,"format":fmt,"caption":caption,"media":[{"path":x} for x in paths],"settings":settings if settings is not None else {"post_type":"post"}}
class RulesTests(unittest.TestCase):
    def test_utf16(self):
        self.assertEqual(p.units("a🎄"),3)
        self.assertEqual(p.validate_item(item(caption="🎄"*1100))["caption_units"],2200)
        with self.assertRaises(ValueError): p.validate_item(item(caption="🎄"*1101))
    def test_limits(self):
        for platform,limit in [("facebook",63206),("tiktok",2000),("pinterest",500)]:
            settings={"post_type":"post"} if platform=="facebook" else {"content_posting_method":"DIRECT_POST","privacy_level":"SELF_ONLY"} if platform=="tiktok" else {"board":"123"}
            p.validate_item(item(platform=platform,caption="a"*limit,settings=settings))
            with self.assertRaises(ValueError): p.validate_item(item(platform=platform,caption="a"*(limit+1),settings=settings))
    def test_tiktok_photo_and_title(self):
        s={"content_posting_method":"DIRECT_POST","privacy_level":"SELF_ONLY","title":"a"*90}
        p.validate_item(item("tiktok","carousel",("a.jpg","b.jpg"),settings=s))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok","carousel",("a.jpg","b.mp4"),settings=s))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok",settings={**s,"title":"a"*91}))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok",settings={**s,"content_posting_method":"UPLOAD"}))
    def test_pinterest_video_cover(self):
        p.validate_item(item("pinterest","video",("a.mp4","cover.jpg"),settings={"board":"12","title":"a"*100}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest","video",("a.mp4",),settings={"board":"12"}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest",settings={"board":"name"}))
    def test_story_and_carousel(self):
        p.validate_item(item("instagram","story",settings={"post_type":"story"}))
        with self.assertRaises(ValueError): p.validate_item(item("instagram","story",("a.mp4",),settings={"post_type":"story"}))
        with self.assertRaises(ValueError): p.validate_item(item("instagram","carousel",("a.jpg",)))
    def test_coverage(self):
        snapshot=[{"id":"a","platform":"instagram","disabled":False},{"id":"b","platform":"facebook","disabled":False},{"id":"c","platform":"tiktok","disabled":True}]
        self.assertEqual(p.coverage({"items":[item()]},snapshot)["missing"],["b"])
        b=item("facebook");b["integration_id"]="b"
        self.assertTrue(p.coverage({"items":[item(),b]},snapshot)["ok"])
        b["caption"]="x"*63207
        self.assertFalse(p.coverage({"items":[item(),b]},snapshot)["ok"])
        b["caption"]="Natal"
        b["platform"]="tiktok"
        self.assertFalse(p.coverage({"items":[item(),b]},snapshot)["ok"])
if __name__=="__main__": unittest.main()
