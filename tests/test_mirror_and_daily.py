"""Instagram 毎日9:00・Googleマップへ毎回転載（one_per_day: false）／1日1本モード・週ファイルを上書きしない・1日の上限"""
import datetime as dt
import json

from crea import common, generate, mirror, publish, publishers, threads_extra
from tests.conftest import at

MON = dt.date(2026, 12, 14)


def cfg():
    return common.config()


def cfg_one():
    """Googleマップ1日1本モード（one_per_day: true）の設定"""
    c = common.config()
    c["channels"]["gbp"]["one_per_day"] = True
    return c


def test_mirror_every_day_when_two_allowed(sandbox):
    c = cfg()
    assert c["channels"]["gbp"]["one_per_day"] is False   # 2026-12-06 院長の判断：毎回Instagramと同じ内容を出す
    sandbox.put_queue("week-2026-12-14.json", [
        {"id": "gbp-1215-1000", "channel": "gbp", "status": "pending", "scheduled_at": "2026-12-15T10:00:00+09:00"}])
    assert all(mirror.skip_reason(MON + dt.timedelta(days=d), c) is None for d in range(7))


def test_instagram_is_daily_at_nine():
    ig = [(d, t) for c, d, t in generate.week_slots(cfg(), MON) if c == "instagram"]
    assert len(ig) == 7 and {t for _, t in ig} == {"9:00"}
    assert sorted(d.weekday() for d, _ in ig) == list(range(7))


def test_posts_per_day_within_limit():
    c = cfg()
    limit = c["safety"]["max_posts_per_day"]
    for start in (MON, dt.date(2026, 12, 28), dt.date(2027, 1, 4)):   # 第1週（LINE配信あり）も含める
        per_day = {}
        for ch, d, t in generate.week_slots(c, start):
            per_day[d] = per_day.get(d, 0) + 1 + (len(threads_extra.EXTRA) if ch == "threads" else 0)
        for d in per_day:
            per_day[d] += 1   # meo-night の1本
            per_day[d] += 1   # Instagramの毎日のGoogleマップ転載
        assert max(per_day.values()) <= limit, per_day   # meo-night の1本も足して上限以内


def test_skip_reason_by_day(sandbox):
    c = cfg_one()
    sandbox.put_queue("week-2026-12-14.json", [
        {"id": "gbp-1215-1000", "channel": "gbp", "status": "pending", "scheduled_at": "2026-12-15T10:00:00+09:00"},
        {"id": "gbp-1216-1000", "channel": "gbp", "status": "skip", "scheduled_at": "2026-12-16T10:00:00+09:00"}])
    r = {d: mirror.skip_reason(MON + dt.timedelta(days=d), c) for d in range(7)}
    assert r[0] is None and r[2] is None                       # 月・水は転載してよい（止めたgbpは数えない）
    assert "gbp-1215-1000" in r[1]                             # 火：同じ日にgbpの予約
    assert "投稿枠" in r[3] and "投稿枠" in r[5]                 # 木・土：gbpの枠の曜日
    assert "meo-night" in r[4] and "meo-night" in r[6]         # 金・日：meo-night の日


def test_mark_keeps_text_and_time(sandbox):
    it = {"id": "instagram-1218-900", "channel": "instagram", "text": "本文", "scheduled_at": "2026-12-18T09:00:00+09:00"}
    before = dict(it)
    assert mirror.mark(it, cfg_one())
    assert it["gbp_mirror"]["status"] == "skip" and {k: it[k] for k in before} == before
    done = {"id": "x", "channel": "instagram", "scheduled_at": "2026-12-18T09:00:00+09:00", "gbp_mirror": {"status": "posted"}}
    assert not mirror.mark(done, cfg_one()) and done["gbp_mirror"]["status"] == "posted"


def test_publish_mirror_respects_mark_and_busy_days(sandbox, monkeypatch):
    calls = []
    monkeypatch.setattr(publishers, "post_gbp", lambda g, url: calls.append(g) or {"post_name": "p"})
    c = cfg_one()
    marked = {"id": "instagram-1219-900", "channel": "instagram", "text": "三島", "scheduled_at": "2026-12-19T09:00:00+09:00",
              "gbp_mirror": {"status": "skip", "reason": "x"}}
    assert publish.mirror_to_gbp(marked, c) is None and calls == []
    busy = {"id": "instagram-1218-900", "channel": "instagram", "text": "三島", "scheduled_at": "2026-12-18T09:00:00+09:00"}
    assert publish.mirror_to_gbp(busy, c) is None and calls == [] and busy["gbp_mirror"]["status"] == "skip"
    free = {"id": "instagram-1216-900", "channel": "instagram", "text": "三島駅南口のCrea", "headline": "見出し",
            "scheduled_at": "2026-12-16T09:00:00+09:00"}
    publish.mirror_to_gbp(free, c)
    assert len(calls) == 1 and free["gbp_mirror"]["status"] == "posted"


def _gen(sandbox, monkeypatch, force):
    monkeypatch.setattr(generate, "QUEUE", sandbox.data / "queue")
    monkeypatch.setattr(generate, "make_card", lambda *a, **k: None)
    monkeypatch.setattr(generate, "notify", lambda *a, **k: None)
    monkeypatch.setattr(generate, "DRY_RUN", True)
    monkeypatch.setenv("START_DATE", "2026-12-14")
    monkeypatch.setenv("FORCE", force)
    generate.main()
    return sandbox.read("queue/week-2026-12-14.json")["items"]


def test_weekly_generation_makes_seven_instagram(sandbox, monkeypatch):
    items = _gen(sandbox, monkeypatch, "0")
    ig = [x for x in items if x["channel"] == "instagram"]
    assert len(ig) == 7 and all(x["scheduled_at"][11:16] == "09:00" for x in ig)
    mirrored = sorted(x["id"] for x in ig if not x.get("gbp_mirror"))
    assert len(mirrored) == 7   # 毎回Instagramと同じ内容をGoogleマップにも（2026-12-06〜）


def test_existing_week_is_never_wiped(sandbox, monkeypatch):
    mine = {"id": "instagram-1217-900", "channel": "instagram", "status": "pending", "text": "手で足した投稿",
            "scheduled_at": "2026-12-17T09:00:00+09:00"}
    old = {"id": "threads-1214-830", "channel": "threads", "status": "pending", "text": "予約中",
           "scheduled_at": "2026-12-14T08:30:00+09:00"}
    sandbox.put_queue("week-2026-12-14.json", [mine, old])
    before = (sandbox.data / "queue" / "week-2026-12-14.json").read_text()
    _gen(sandbox, monkeypatch, "0")                                     # 日曜の定時生成：作成済みなら何もしない
    assert (sandbox.data / "queue" / "week-2026-12-14.json").read_text() == before
    items = _gen(sandbox, monkeypatch, "1")                             # FORCE=1 でも消さない・空き枠だけ足す
    by = {x["id"]: x for x in items}
    assert by["instagram-1217-900"]["text"] == "手で足した投稿" and by["threads-1214-830"]["text"] == "予約中"
    assert len([x for x in items if x["id"] == "instagram-1217-900"]) == 1
    assert len([x for x in items if x["channel"] == "instagram"]) == 7
    _gen(sandbox, monkeypatch, "1")                                     # 2回目は空き枠がないので変わらない
    assert len(sandbox.read("queue/week-2026-12-14.json")["items"]) == len(items)


def test_gbp_text_replaces_comment_dm_call():
    it = {"text": "朝の腰\n💬コメントに「相談」と書いてくださった方に、LINEのご相談窓口をDMでお送りします\n#三島", "headline": ""}
    t = publish.ig_to_gbp_text(it, cfg())
    assert "コメント" not in t and "LINEからお気軽に" in t and "#三島" not in t


def test_hpb_body_limit_1000():
    from crea import compliance
    ok = "タイトル三島\n" + "あ" * 1000
    over = "タイトル三島\n" + "あ" * 1001
    assert not [i for i in compliance.check(ok, "hpb_blog") if i["category"] == "文字数オーバー"]
    assert [i for i in compliance.check(over, "hpb_blog") if i["category"] == "文字数オーバー"]
