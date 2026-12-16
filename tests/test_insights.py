"""反応集め（Instagram の失敗理由・経過時間ごとの記録・1日1回）"""
import json

from crea import insights
from tests.conftest import Resp, at

IG_POST = {"id": "instagram-1203-900", "channel": "instagram", "status": "posted", "topic": "肩",
           "text": "朝の肩、重くないですか？\n本文", "scheduled_at": "2026-12-03T09:00:00+09:00",
           "posted_at": "2026-12-03T09:01:00+09:00", "result": {"media_id": "IG1"}}
TH_POST = {"id": "threads-1203-830", "channel": "threads", "status": "posted", "topic": "夜のストレッチ",
           "text": "寝る前に1分だけ\n本文", "scheduled_at": "2026-12-03T08:30:00+09:00",
           "posted_at": "2026-12-03T08:31:00+09:00", "result": {"media_id": "TH1"}}


class FakeMeta:
    """Meta / Threads のAPIのふり。insights の答え方を切り替えられる。"""

    def __init__(self, ig_insights="ok", views=10):
        self.ig_insights, self.views, self.calls = ig_insights, views, []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        if url.endswith("/debug_token"):
            return Resp(200, {"data": {"scopes": ["instagram_basic", "instagram_content_publish"]}})
        if "graph.threads.net" in url:
            return Resp(200, {"data": [{"name": "views", "values": [{"value": self.views}]},
                                       {"name": "likes", "values": [{"value": 1}]},
                                       {"name": "replies", "values": [{"value": 0}]}]})
        if url.endswith("/insights"):
            if self.ig_insights == "no_permission":
                return Resp(400, {"error": {"message": "(#10) Application does not have permission for this action",
                                            "code": 10}})
            metric = params["metric"]
            if self.ig_insights == "bad_metric" and "," in metric:
                return Resp(400, {"error": {"message": "(#100) metric[4] must be one of ...", "code": 100}})
            if self.ig_insights == "bad_metric" and metric == "total_interactions":
                return Resp(400, {"error": {"message": "(#100) invalid metric", "code": 100}})
            names = metric.split(",")
            return Resp(200, {"data": [{"name": n, "values": [{"value": {"reach": 40, "saved": 2}.get(n, 1)}]}
                                       for n in names]})
        return Resp(200, {"like_count": 4, "comments_count": 1})


def _use(monkeypatch, fake):
    monkeypatch.setattr(insights.requests, "get", fake.get)
    monkeypatch.setenv("IG_ACCESS_TOKEN", "SECRET_IG")
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "SECRET_TH")


def test_get_reports_error_and_hides_token(monkeypatch):
    monkeypatch.setattr(insights.requests, "get", lambda *a, **k: Resp(400, {"error": {
        "message": "bad token SECRET_IG", "code": 190}}))
    body, err = insights._get("https://x", {"access_token": "SECRET_IG"})
    assert body == {} and "HTTP 400" in err and "code=190" in err and "SECRET_IG" not in err


def test_instagram_permission_error_is_recorded_not_dropped(sandbox, monkeypatch):
    sandbox.put_queue("week-2026-11-30.json", [IG_POST])
    _use(monkeypatch, FakeMeta(ig_insights="no_permission"))
    perf = insights.collect(at("2026-12-04T10:00:00+09:00"))
    st = perf["fetch_status"]["instagram"]
    assert st["failed"] == 1
    joined = " ".join(st["reasons"])
    assert "code=10" in joined and "instagram_manage_insights" in joined and "pages_read_engagement" in joined
    p = perf["posts"][0]
    assert p["metrics"]["likes"] == 4 and "reach" not in p["metrics"]   # 取れた分は残す
    insights._alert_new_failures(perf)
    insights._alert_new_failures(perf)                                    # 同じ理由は2回送らない
    assert len(sandbox.mails) == 1 and "取れていません" in sandbox.mails[0][0]


def test_instagram_falls_back_one_metric_at_a_time(sandbox, monkeypatch):
    sandbox.put_queue("week-2026-11-30.json", [IG_POST])
    _use(monkeypatch, FakeMeta(ig_insights="bad_metric"))
    perf = insights.collect(at("2026-12-04T10:00:00+09:00"))
    m = perf["posts"][0]["metrics"]
    assert m["reach"] == 40 and m["saved"] == 2 and "total_interactions" not in m
    assert any("total_interactions" in r for r in perf["fetch_status"]["instagram"]["reasons"])


def test_checkpoints_keep_same_elapsed_time(sandbox, monkeypatch):
    sandbox.put_queue("week-2026-11-30.json", [TH_POST])
    fake = FakeMeta(views=10)
    _use(monkeypatch, fake)
    insights.collect(at("2026-12-04T09:00:00+09:00"))                # 24.5時間後
    fake.views = 30
    insights.collect(at("2026-12-06T10:00:00+09:00"))                # 73.5時間後
    fake.views = 99
    insights.collect(at("2026-12-09T08:00:00+09:00"))                # 143.5時間後（7日前）→ 何も足さない
    cps = json.loads(sandbox.data.joinpath("performance.json").read_text())["posts"][0]["checkpoints"]
    assert cps["24h"]["views"] == 10 and cps["72h"]["views"] == 30 and "7d" not in cps
    assert cps["24h"]["elapsed_h"] == 24.5


def test_missed_window_is_left_empty():
    assert insights.due_labels(40, {}) == []          # 24時間の記録は36時間までに取れなければ空けておく
    assert insights.due_labels(300, {}) == []
    assert insights.due_labels(25, {}) == ["24h"]
    assert insights.due_labels(170, {"24h": {}, "72h": {}}) == ["7d"]


def test_capture_due_skips_old_posts(sandbox, monkeypatch):
    old = dict(TH_POST, id="threads-1101-830", posted_at="2026-11-01T08:31:00+09:00")
    sandbox.put_queue("week-2026-10-26.json", [old])
    fake = FakeMeta()
    _use(monkeypatch, fake)
    insights.capture_due(at("2026-12-04T09:00:00+09:00"))
    # 古い投稿の数字は30分ごとに取りにいかない（手で出したリールを見つけるための一覧・トークン確認の1回だけは可）
    assert not [u for u, _ in fake.calls if "TH1" in u or "IG1" in u or u.endswith("/insights")]
    assert len(fake.calls) <= 1


def test_full_refresh_only_once_a_day(sandbox, monkeypatch):
    sandbox.put_queue("week-2026-11-30.json", [TH_POST])
    fake = FakeMeta()
    _use(monkeypatch, fake)
    monkeypatch.setattr(insights, "now", lambda: at("2026-12-04T21:43:00+09:00"))
    import crea.gbp_perf as g
    monkeypatch.setattr(g, "main", lambda *a, **k: None)
    insights.main(report=False)
    n = len(fake.calls)
    insights.main(report=False)
    assert n > 0 and len(fake.calls) == n
