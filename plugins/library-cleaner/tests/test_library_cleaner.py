import json, os, sys, time, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import library_cleaner as lc

OLD = time.time() - 3 * 86400


class FakeStash:
    def __init__(self, stashes, known=()):
        self.stashes, self.known, self.ex = stashes, set(known), []
    def library(self):
        return {"stashes": self.stashes, "excludes": ["(?i)/downloads/"], "videoExtensions": [], "galleryExtensions": []}
    def known_files(self):
        return self.known, set()
    def add_exclude(self, log):
        self.ex.append(lc.TRASH_EXCLUDE)


def mk(root, rel, old=True):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write("x")
    if old:
        os.utime(p, (OLD, OLD))
    return p


def age_dirs(root):
    for dp, dns, fns in os.walk(root):
        os.utime(dp, (OLD, OLD))


def build():
    t = tempfile.mkdtemp()
    xxx, img = os.path.join(t, "xxx"), os.path.join(t, "whisparr")
    mk(xxx, "Studio/Scene A.mp4"); mk(xxx, "Studio/Scene A-poster.png"); mk(xxx, "Studio/Scene A.nfo")
    mk(xxx, "Studio/Scene A(1)-background.png")
    mk(xxx, "Studio/Gone-poster.png"); mk(xxx, "Studio/Gone-Performer-Jane-Doe-image.png"); mk(xxx, "Studio/Gone.nfo")
    mk(xxx, "Studio/notes.log"); mk(xxx, "Studio/Thumbs.db"); mk(xxx, "Studio/._Scene A.mp4"); mk(xxx, "Studio/x.mp4.part")
    mk(xxx, "Orphans/Only-poster.png"); os.makedirs(os.path.join(xxx, "Empty/Deeper"))
    mk(xxx, "downloads/Keep-poster.png"); mk(xxx, "Studio/New-poster.png", old=False)
    mk(xxx, "Gal/set.zip"); mk(xxx, "Gal/cover.jpg")
    mk(img, "performers/Jane.jpg"); mk(img, "performers/Jane-poster.jpg"); mk(img, "known/pic.png")
    age_dirs(t)
    stashes = [{"path": xxx, "excludeImage": True}, {"path": img, "excludeImage": False}]
    return t, xxx, img, FakeStash(stashes, known={os.path.join(img, "known/pic.png")})


def run(st, cfg, mode):
    c = lc.Cleaner(st, cfg, lc.Log())
    c.run(mode)
    return c


def test_preview_changes_nothing():
    t, xxx, img, st = build()
    before = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(t) for f in fs)
    run(st, {}, "preview")
    assert before == sorted(os.path.join(dp, f) for dp, _, fs in os.walk(t) for f in fs)


def test_plan_kinds():
    t, xxx, img, st = build()
    c = lc.Cleaner(st, {}, lc.Log())
    plan = c.plan(st.library(), st.known, set())
    files = {os.path.relpath(p, t): k for r in plan.values() for p, k, _ in r["files"]}
    assert files["xxx/Studio/Gone-poster.png"] == "orphan"
    assert files["xxx/Studio/Gone-Performer-Jane-Doe-image.png"] == "orphan"
    assert files["xxx/Studio/Gone.nfo"] == "orphan"
    assert files["xxx/Studio/Scene A-poster.png"] == "artwork"
    assert files["xxx/Studio/Scene A(1)-background.png"] == "artwork"
    assert files["xxx/Studio/Thumbs.db"] == "junk" and files["xxx/Studio/._Scene A.mp4"] == "junk"
    assert files["xxx/Studio/x.mp4.part"] == "junk"
    assert files["whisparr/performers/Jane-poster.jpg"] == "orphan"
    for keep in ["xxx/Studio/Scene A.mp4", "xxx/Studio/notes.log", "xxx/downloads/Keep-poster.png",
                 "xxx/Studio/New-poster.png", "xxx/Gal/set.zip", "whisparr/performers/Jane.jpg", "whisparr/known/pic.png"]:
        assert keep not in files, keep
    dirs = {os.path.relpath(d, t) for r in plan.values() for d in r["dirs"]}
    assert {"xxx/Empty/Deeper", "xxx/Empty", "xxx/Orphans"} <= dirs
    assert "xxx/Studio" not in dirs and "xxx" not in dirs


def test_keep_with_video():
    t, xxx, img, st = build()
    c = lc.Cleaner(st, {"keepSidecarsWithVideo": True}, lc.Log())
    files = {os.path.relpath(p, t) for r in c.plan(st.library(), st.known, set()).values() for p, _, _ in r["files"]}
    assert "xxx/Studio/Scene A-poster.png" not in files and "xxx/Studio/Gone-poster.png" in files


def test_clean_restore_purge():
    t, xxx, img, st = build()
    c = run(st, {}, "clean")
    assert st.ex == [lc.TRASH_EXCLUDE]
    assert not os.path.exists(os.path.join(xxx, "Studio/Gone-poster.png"))
    assert os.path.exists(os.path.join(xxx, lc.TRASH, c.stamp, "Studio/Gone-poster.png"))
    assert not os.path.exists(os.path.join(xxx, "Empty")) and not os.path.exists(os.path.join(xxx, "Orphans"))
    assert os.path.exists(os.path.join(xxx, "Studio/Scene A.mp4"))
    run(st, {}, "restore")
    assert os.path.exists(os.path.join(xxx, "Studio/Gone-poster.png")) and os.path.exists(os.path.join(xxx, "Orphans/Only-poster.png"))
    assert os.path.isdir(os.path.join(xxx, "Empty/Deeper"))
    assert not os.path.exists(os.path.join(xxx, lc.TRASH, c.stamp))
    # purge: an old run is removed, a new one kept
    os.makedirs(os.path.join(xxx, lc.TRASH, "20200101-000000/a")); os.makedirs(os.path.join(xxx, lc.TRASH, "29990101-000000"))
    run(st, {"trashDays": 14}, "purge")
    assert not os.path.exists(os.path.join(xxx, lc.TRASH, "20200101-000000"))
    assert os.path.exists(os.path.join(xxx, lc.TRASH, "29990101-000000"))


def test_trash_not_rescanned():
    t, xxx, img, st = build()
    run(st, {}, "clean")
    c = lc.Cleaner(st, {}, lc.Log())
    plan = c.plan(st.library(), st.known, set())
    assert not any(lc.TRASH in p for r in plan.values() for p, _, _ in r["files"])
    assert not any(lc.TRASH in d for r in plan.values() for d in r["dirs"])
