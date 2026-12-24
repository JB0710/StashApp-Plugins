import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import similar_performers as sp

PAGE = '''<h2>Bio</h2><a href="/performer/not-this">x</a><!-- Order 6: Similar Performers --> <div> <h2>Similar Performers</h2>
<div class="grid"> <a href="/performer/gemma-lou" class="group"><img src="https://babewiki.com/images/gemma_lou.webp" alt="">
<h3><span class="truncate">Gemma Lou</span></h3><div></div></a><a href="/performer/kira-clark" class="group">
<img src="https://babewiki.com/images/kira.webp"><h3><span class="truncate">Kira Clark &amp; Co</span></h3>
<span class="flex"><span>x</span><span class="truncate">Russia</span></span></a></div></div><!-- Order 7: FAQ --><a href="/performer/after">y</a>'''


def test_parse():
    r = sp.parse_similar(PAGE)
    assert [x["slug"] for x in r] == ["gemma-lou", "kira-clark"]
    assert r[1]["name"] == "Kira Clark & Co" and r[1]["country"] == "Russia" and r[0]["country"] == ""
    assert r[0]["image"].endswith("gemma_lou.webp") and r[0]["url"] == "https://babewiki.com/performer/gemma-lou"


def test_slug():
    assert sp.slugify("Lorelai Leigh") == "lorelai-leigh"
    assert sp.slugify("Didi ChopChop (II)") == "didi-chopchop"
    assert sp.slugify("Mia Malkova!") == "mia-malkova"


def test_no_section():
    assert sp.parse_similar("<html>nothing</html>") == []


class FakeStash:
    def gql(self, q, v=None):
        return {"findPerformers": {"performers": [
            {"id": "5", "name": "Gemma Lou", "alias_list": [], "image_path": "/i/5", "favorite": True, "scene_count": 3},
            {"id": "9", "name": "Someone", "alias_list": ["Kira Clark & Co"], "image_path": "", "favorite": False, "scene_count": 1}]}}


def test_match_local():
    people = sp.parse_similar(PAGE)
    sp.match_local(FakeStash(), people)
    assert people[0]["local"]["id"] == "5" and people[0]["local"]["favorite"]
    assert people[1]["local"]["id"] == "9"
