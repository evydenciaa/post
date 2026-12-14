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
        tiktok_settings={"content_posting_method":"DIRECT_POST","privacy_level":"SELF_ONLY","duet":False,"stitch":False,"comment":True,"autoAddMusic":"no","brand_content_toggle":False,"brand_organic_toggle":False}
        for platform,limit in [("facebook",63206),("tiktok",2000),("pinterest",500)]:
            settings={"post_type":"post"} if platform=="facebook" else dict(tiktok_settings) if platform=="tiktok" else {"board":"123"}
            p.validate_item(item(platform=platform,caption="a"*limit,settings=settings))
            with self.assertRaises(ValueError): p.validate_item(item(platform=platform,caption="a"*(limit+1),settings=settings))
    def test_tiktok_photo_and_title(self):
        s={"content_posting_method":"DIRECT_POST","privacy_level":"SELF_ONLY","duet":False,"stitch":False,"comment":True,"autoAddMusic":"no","brand_content_toggle":False,"brand_organic_toggle":False,"title":"a"*90}
        p.validate_item(item("tiktok","carousel",("a.jpg","b.jpg"),settings=s))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok","carousel",("a.jpg","b.mp4"),settings=s))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok",settings={**s,"title":"a"*91}))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok",settings={**s,"content_posting_method":"UPLOAD"}))
        for missing_key in ("duet","stitch","comment","autoAddMusic","brand_content_toggle","brand_organic_toggle"):
            bad = {k: v for k, v in s.items() if k != missing_key}
            with self.subTest(missing=missing_key), self.assertRaises(ValueError):
                p.validate_item(item("tiktok","photo",("a.jpg",),settings=bad))
        with self.assertRaises(ValueError):
            p.validate_item(item("tiktok","photo",("a.jpg",),settings={**s,"privacy_level":"ANYONE"}))
        with self.assertRaises(ValueError):
            p.validate_item(item("tiktok","photo",("a.jpg",),settings={**s,"autoAddMusic":"maybe"}))
        with self.assertRaises(ValueError):
            p.validate_item(item("tiktok","photo",("a.jpg",),settings={**s,"video_made_with_ai":False}))
    def test_pinterest_video_cover(self):
        p.validate_item(item("pinterest","video",("a.mp4","cover.jpg"),settings={"board":"12","title":"a"*100,"link":"https://example.com"}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest","video",("a.mp4",),settings={"board":"12"}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest",settings={"board":"name"}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest",settings={"board":12}))
        with self.assertRaises(ValueError): p.validate_item(item("pinterest",settings={"board":"12","link":"ftp://example.com"}))
    def test_live_limits_can_only_tighten_local_limits(self):
        settings = {"board": "12", "title": "Natal"}
        plan = {"items": [item("pinterest", caption="🎄abc", settings=settings)]}
        self.assertFalse(p.lint(plan, {"pinterest": {"maxLength": 4}})[0]["ok"])
        schemas = {"pinterest": {"maxLength": 600, "settings": {"properties": {"title": {"maxLength": 4}}}}}
        self.assertFalse(p.lint(plan, schemas)[0]["ok"])
        settings["title"] = "Foto"
        self.assertEqual(p.lint(plan, schemas)[0]["caption_limit"], 500)
        self.assertFalse(p.lint(plan, {})[0]["ok"])
    def test_story_and_carousel(self):
        p.validate_item(item("instagram","story",settings={"post_type":"story"}))
        p.validate_item(item("instagram","photo",settings={"post_type":"post","made_with_ai":False}))
        p.validate_item(item("facebook","photo",settings={"post_type":"post","made_with_ai":False}))
        with self.assertRaises(ValueError): p.validate_item(item("instagram","photo",settings={"post_type":"post","made_with_ai":True}))
        with self.assertRaises(ValueError): p.validate_item(item("facebook","photo",settings={"post_type":"post","made_with_ai":True}))
        with self.assertRaises(ValueError): p.validate_item(item("tiktok","video",("a.mp4",),settings={"content_posting_method":"DIRECT_POST","privacy_level":"SELF_ONLY","duet":False,"stitch":False,"comment":True,"autoAddMusic":"no","brand_content_toggle":False,"brand_organic_toggle":False,"video_made_with_ai":True}))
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
    def test_placeholder_blocked(self):
        with self.assertRaises(ValueError): p.validate_item(item(caption="TODO: legenda"))
    def test_commercial_tiktok(self):
        row=item("tiktok",settings=dict(p.RULES["tiktok"]["default_settings"]))
        row["campaign"]="natal-2026"
        p.validate_item(row)
        row["settings"]["brand_organic_toggle"]=False
        with self.assertRaises(ValueError): p.validate_item(row)
if __name__=="__main__": unittest.main()
