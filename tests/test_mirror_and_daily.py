"""Instagram の枠と Googleマップ転載（config.yaml に従う）／転載オン時の1日1本モード・週ファイルを上書きしない・1日の上限

2026-12-13〜の設定：Instagram は木・金・土 9:00 だけ（リール動画にして別タスクが投稿）、画像の転載はオフ（mirror_to_gbp: false）、
Googleマップ専用投稿は火曜だけ。転載ロジック自体は、転載オンに戻したときのために設定を固定したテスト用 config で確かめる。"""
import datetime as dt
import json

from crea import common, generate, mirror, publish, publishers, threads_extra
from tests.conftest import at

MON = dt.date(2026, 12, 14)


def cfg():
    return common.config()


def ig_slots(c=None):
    return (c or cfg())["channels"]["instagram"]["slots"]


def cfg_mirror_on():
    """転載オン・毎回転載（one_per_day: false）のテスト用設定"""
    c = common.config()
    c["channels"]["instagram"]["mirror_to_gbp"] = True
    c["channels"]["gbp"]["one_per_day"] = False
    return c


def cfg_one():
    """転載オン・Googleマップ1日1本モード（one_per_day: true）。gbp の枠は木・土に固定して曜日の判定を確かめる"""
    c = cfg_mirror_on()
    c["channels"]["gbp"]["one_per_day"] = True
    c["channels"]["gbp"]["slots"] = [{"day": "thu", "time": "10:00"}, {"day": "sat", "time": "9:00"}]
    c["channels"]["instagram"]["no_mirror_weekdays"] = ["fri", "sun"]
    return c


def test_mirror_off_means_no_gbp_copy(sandbox, monkeypatch):
    """今の設定（転載オフ）では、どの曜日もGoogleマップへ画像を転載しない（リール動画と二重にならない）"""
    c = cfg()
    assert c["channels"]["instagram"]["mirror_to_gbp"] is False   # 2026-12-13 院長の指示
    assert all(mirror.skip_reason(MON + dt.timedelta(days=d), c) == "転載の設定がオフ" for d in range(7))
    calls = []
    monkeypatch.setattr(publishers, "post_gbp", lambda g, url: calls.append(g) or {"post_name": "p"})
    it = {"id": "instagram-1217-900", "channel": "instagram", "text": "三島駅南口のCrea", "scheduled_at": "2026-12-17T09:00:00+09:00"}
    assert publish.mirror_to_gbp(it, c) is None and calls == []


def test_mirror_every_day_when_two_allowed(sandbox):
    c = cfg_mirror_on()
    sandbox.put_queue("week-2026-12-14.json", [
        {"id": "gbp-1215-1000", "channel": "gbp", "status": "pending", "scheduled_at": "2026-12-15T10:00:00+09:00"}])
    assert all(mirror.skip_reason(MON + dt.timedelta(days=d), c) is None for d in range(7))


def test_instagram_slots_follow_config():
    """Instagram の枠は config.yaml のとおり（今は木・金・土の9:00）。枠が無い曜日に作らない"""
    want = sorted((generate.DAYS.index(s["day"]), s["time"]) for s in ig_slots())
    ig = [(d, t) for c, d, t in generate.week_slots(cfg(), MON) if c == "instagram"]
    assert sorted((d.weekday(), t) for d, t in ig) == want
    assert {s["day"] for s in ig_slots()} == {"thu", "fri", "sat"} and {s["time"] for s in ig_slots()} == {"9:00"}


def test_threads_is_three_a_day():
    """Threads は21:00の2連＋追加2本（12:30・20:00）＝1日3本（2026-12-11 院長の指示）"""
    c = cfg()
    th = [(d, t) for ch, d, t in generate.week_slots(c, MON) if ch == "threads"]
    assert len(th) == 7 and {t for _, t in th} == {"21:00"}
    assert sorted(t for t, _, _ in threads_extra.EXTRA) == ["12:30", "20:00"]
    assert 1 + len(threads_extra.EXTRA) == c["channels"]["threads"]["posts_per_day"] == 3


def test_posts_per_day_within_limit():
    c = cfg()
    limit = c["safety"]["max_posts_per_day"]
    for start in (MON, dt.date(2026, 12, 28), dt.date(2027, 1, 4)):   # 第1週（LINE配信あり）も含める
        per_day = {}
        for ch, d, t in generate.week_slots(c, start):
            per_day[d] = per_day.get(d, 0) + 1 + (len(threads_extra.EXTRA) if ch == "threads" else 0)
        for d in per_day:
            per_day[d] += 1   # meo-night の1本
            if c["channels"]["instagram"].get("mirror_to_gbp"):
                per_day[d] += 1   # Instagramのその日のGoogleマップ転載（転載オンのときだけ）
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


def test_weekly_generation_follows_instagram_slots(sandbox, monkeypatch):
    items = _gen(sandbox, monkeypatch, "0")
    ig = [x for x in items if x["channel"] == "instagram"]
    assert len(ig) == len(ig_slots()) and all(x["scheduled_at"][11:16] == "09:00" for x in ig)
    assert sorted(x["scheduled_at"][:10] for x in ig) == ["2026-12-17", "2026-12-18", "2026-12-19"]   # 木・金・土
    # 転載オフ（2026-12-13〜）：どれもGoogleマップへは画像転載しない印が付く
    assert all((x.get("gbp_mirror") or {}).get("status") == "skip" for x in ig)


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
    assert len([x for x in items if x["channel"] == "instagram"]) == len(ig_slots())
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


def test_nightly_insights_is_forced():
    """夜21:40の反応集めは FORCE=1（予備の daily-insights.yml が朝に遅れて動いても夜の本番を見送らない。2026-12-15）"""
    from pathlib import Path
    y = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "publish.yml").read_text()
    assert 'FORCE=1 python -c "from crea import insights; insights.main(report=False)"' in y
    assert "daily_insights_last.txt" in y   # 1日1回の歯止めは残す


def test_instagram_reel_only_never_posts_image(sandbox, monkeypatch):
    """院長の指示 2026-12-18：Instagram はリール動画だけ。予約の画像は時刻を過ぎても自動公開しない"""
    assert cfg()["channels"]["instagram"].get("reel_only") is True
    q = {"week": "2026-12-14", "items": [{"id": "instagram-1219-900", "channel": "instagram", "text": "三島駅南口のCrea",
         "scheduled_at": "2026-12-19T09:00:00+09:00", "status": "pending", "image": "x.jpg"}]}
    (sandbox.data / "queue" / "week-2026-12-14.json").write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
    posted = []
    monkeypatch.setattr(publishers, "post_instagram", lambda it: posted.append(it) or {"media_id": "M"})
    monkeypatch.setattr(publish, "now", lambda: at("2026-12-19T09:05:00+09:00"))
    monkeypatch.setattr(publish, "notify", lambda *a, **k: None)
    monkeypatch.setattr(threads_extra, "fill", lambda c: None)
    publish.main()
    it = sandbox.read("queue/week-2026-12-14.json")["items"][0]
    assert posted == [] and it["status"] == "skip"
