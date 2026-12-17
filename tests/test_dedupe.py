"""二重投稿の防止（院長の指示 2026-12-14：必須）。このテストが落ちる変更は main に入れない。"""
from crea import publishers as P, dedupe
from tests.conftest import Resp


def _env(monkeypatch):
    for k, v in {"THREADS_ACCESS_TOKEN": "t", "IG_ACCESS_TOKEN": "t", "IG_USER_ID": "1",
                 "IG_LOCATION_ID": "9", "GBP_ACCOUNT_ID": "a", "GBP_LOCATION_ID": "l"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(P, "DRY_RUN", False)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(dedupe.time, "sleep", lambda s: None)
    monkeypatch.setattr(P, "image_public_url", lambda x: "https://example.com/a.png")


def test_threads_already_posted_is_not_posted_again(monkeypatch):
    _env(monkeypatch)
    posts = []
    monkeypatch.setattr(P.requests, "get", lambda url, **k: Resp(200, {"data": [{"id": "M1", "text": "三島の\n冷え対策"}]}))
    monkeypatch.setattr(P.requests, "post", lambda url, **k: posts.append(url) or Resp(200, {"id": "X"}))
    assert P.post_threads({"text": "三島の 冷え対策"})["media_id"] == "M1" and posts == []


def test_threads_500_but_published_counts_as_posted(monkeypatch):
    _env(monkeypatch)
    calls, seen = [], {"n": 0}

    def get(url, params=None, **k):
        if url.endswith("/threads"):
            seen["n"] += 1
            return Resp(200, {"data": [] if seen["n"] == 1 else [{"id": "M2", "text": "本文"}]})
        return Resp(200, {"status": "PUBLISHED"})

    def post(url, **k):
        calls.append(url.rsplit("/", 1)[1])
        return Resp(200, {"id": "C1"}) if url.endswith("/threads") else Resp(500, {"error": "unknown"})
    monkeypatch.setattr(P.requests, "get", get)
    monkeypatch.setattr(P.requests, "post", post)
    assert P.post_threads({"text": "本文"})["media_id"] == "M2"
    assert calls.count("threads_publish") == 1          # 公開を2回送らない


def test_threads_500_then_retry_succeeds(monkeypatch):
    _env(monkeypatch)
    seq = iter([Resp(500, {}), Resp(200, {"id": "M3"})])
    monkeypatch.setattr(P.requests, "get", lambda url, **k: Resp(200, {"data": [], "status": "FINISHED"}))
    monkeypatch.setattr(P.requests, "post", lambda url, **k: Resp(200, {"id": "C"}) if url.endswith("/threads") else next(seq))
    assert P.post_threads({"text": "本文"})["media_id"] == "M3"


def test_instagram_already_posted_is_not_posted_again(monkeypatch):
    _env(monkeypatch)
    posts = []
    monkeypatch.setattr(P.requests, "get", lambda url, **k: Resp(200, {"data": [{"id": "IG1", "caption": "三島 肩こり #三島"}]}))
    monkeypatch.setattr(P.requests, "post", lambda url, **k: posts.append(url) or Resp(200, {"id": "X"}))
    assert P.post_instagram({"text": "三島 肩こり\n#三島", "image": "a.png"})["media_id"] == "IG1" and posts == []


def test_gbp_already_posted_is_not_posted_again(monkeypatch):
    _env(monkeypatch)
    posts = []
    monkeypatch.setattr(P, "_google_token", lambda: "g")
    monkeypatch.setattr(P.requests, "get", lambda url, **k: Resp(200, {"localPosts": [{"name": "p/1", "summary": "三島の整体"}]}))
    monkeypatch.setattr(P.requests, "post", lambda url, **k: posts.append(url) or Resp(200, {"name": "p/2"}))
    assert P.post_gbp({"text": "三島の整体"}, "https://lin.ee/x")["post_name"] == "p/1" and posts == []


def test_every_publisher_checks_for_duplicates():
    """投稿する関数を増やした・書き換えたときも、二重投稿の確認を外さない"""
    import inspect
    src = inspect.getsource(P)
    for fn, check in [(P.post_instagram, "find_instagram"), (P._threads_one, "find_threads"), (P.post_gbp, "find_gbp")]:
        assert check in inspect.getsource(fn), f"{fn.__name__} に二重投稿の確認がありません"
    assert src.count("threads_publish") == 1 and src.count("media_publish") == 1


def test_wrong_account_never_posts(monkeypatch):
    """別アカウントの鍵が入っていたら、1本も出さない（院長の指示 2026-12-18）"""
    import pytest
    _env(monkeypatch)
    posts = []
    monkeypatch.setattr(P.requests, "get", lambda url, **k: Resp(200, {"username": "k2breakorder", "data": []}))
    monkeypatch.setattr(P.requests, "post", lambda url, **k: posts.append(url) or Resp(200, {"id": "X"}))
    with pytest.raises(RuntimeError):
        P.post_threads({"text": "三島"})
    with pytest.raises(RuntimeError):
        P.post_instagram({"text": "三島", "image": "a.png"})
    assert posts == []
