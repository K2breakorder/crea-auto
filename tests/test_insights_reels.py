"""予約投稿を通さず出したリールの集計・削除された投稿の扱い"""
from crea import insights
from tests.conftest import Resp, at
from tests.test_insights import FakeMeta, IG_POST, _use

REEL = {"id": "R1", "caption": "朝、足が重くないですか？\n本文", "timestamp": "2026-12-03T23:13:00+0000",
        "media_type": "VIDEO", "media_product_type": "REELS"}
OLD = dict(REEL, id="R0", timestamp="2026-10-01T00:00:00+0000")
NOT_FOUND = Resp(400, {"error": {"message": "Unsupported get request. Object with ID 'IG1' does not exist", "code": 100}})


class Fake(FakeMeta):
    def __init__(self, media, gone=(), list_ok=True):
        super().__init__()
        self.media, self.gone, self.list_ok = media, gone, list_ok

    def get(self, url, params=None, timeout=None):
        if url.endswith("/IGUSER/media"):
            return Resp(200, {"data": self.media}) if self.list_ok else Resp(400, {"error": {"message": "x", "code": 190}})
        if any(f"/{g}" in url for g in self.gone):
            return NOT_FOUND
        return super().get(url, params, timeout)


def _run(sandbox, monkeypatch, fake, when="2026-12-05T10:00:00+09:00", queue=(IG_POST,)):
    sandbox.put_queue("week-2026-11-30.json", list(queue))
    _use(monkeypatch, fake)
    monkeypatch.setenv("IG_USER_ID", "IGUSER")
    perf = insights.collect(at(when))
    return {p["id"]: p for p in perf["posts"]}, perf


def test_reel_posted_by_hand_is_collected(sandbox, monkeypatch):
    fake = Fake([REEL, OLD, {**REEL, "id": "IG1"}])
    got, perf = _run(sandbox, monkeypatch, fake)
    r = got["instagram-media-R1"]
    assert r["kind"] == "reel" and r["metrics"]["reach"] == 40 and "ig_reels_avg_watch_time" in r["metrics"]
    assert r["posted_at"].startswith("2026-12-04T08:13") and "24h" in r["checkpoints"]
    assert set(got) == {"instagram-1203-900", "instagram-media-R1"}       # 予約投稿と二重に数えない・古い投稿は追わない
    assert "ig_reels_avg_watch_time" not in got["instagram-1203-900"]["metrics"]


def test_deleted_post_leaves_no_fake_zero(sandbox, monkeypatch):
    got, perf = _run(sandbox, monkeypatch, Fake([REEL], gone=("IG1",)))
    p = got["instagram-1203-900"]
    assert p["gone"] and p["metrics"] == {} and p["score"] is None and p["checkpoints"] == {}
    assert perf["fetch_status"]["instagram"]["failed"] == 0


def test_not_marked_deleted_when_account_is_unreadable(sandbox, monkeypatch):
    got, perf = _run(sandbox, monkeypatch, Fake([], gone=("IG1",), list_ok=False))
    assert "gone" not in got["instagram-1203-900"] and perf["fetch_status"]["instagram"]["failed"] == 1
