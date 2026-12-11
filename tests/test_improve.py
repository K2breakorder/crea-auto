"""改善会議（集計・判定・案の確かめ・記録・メール）と、生成への反映"""
import datetime as dt
import json

from crea import improve, generate, common
from tests.conftest import at

D = dt.date(2026, 12, 6)


def th(i, day, time="22:30", views=10, kind="extra", first="寝る前に肩をゆるめる", topic="寝る前の呼吸"):
    return {"id": f"threads-{day}-{i}", "channel": "threads", "kind": kind, "topic": topic, "first_line": first,
            "scheduled_at": f"{day}T{time}:00+09:00", "posted_at": f"{day}T{time}:30+09:00",
            "checkpoints": {"24h": {"views": views, "likes": 0, "replies": 0}}}


def perf(posts):
    return {"posts": posts}


def test_features():
    p = th(1, "2026-11-30", time="08:30", kind="main", first="朝の肩、重くないですか？")
    f = improve.features(p, None)
    assert f["stage"] == "A" and f["time"] == "8:30" and f["first_line_style"] == "体の場所＋場面"
    assert improve.features(th(1, "2026-12-06", time="08:30", kind="main"), None)["stage"] == "D"
    assert improve.first_line_style("それ、我慢していませんか？") == "問いかけ"
    assert improve.theme_type({"topic": "寝る前の呼吸", "first_line": ""}) == "セルフケア"


def test_only_same_checkpoint_is_compared():
    p1 = th(1, "2026-12-01", views=10)
    p2 = dict(th(2, "2026-12-01"), checkpoints={"72h": {"views": 90}})
    obs = improve.observations(perf([p1, p2]), {}, None)
    assert improve.agg(obs, "threads", "views", "24h") == (10, 1)
    assert improve.agg(obs, "threads", "views", "72h") == (90, 1)


def _item(**kw):
    base = {"id": "imp-1", "channel": "threads", "dim": "time", "value": "18:30", "change": "帰り道のひと工夫を入れる",
            "metric": {"name": "views", "checkpoint": "24h"}, "baseline": {"value": 4.0, "n": 6},
            "started": "2026-11-22", "status": "試し中", "judge_on": "2026-12-06", "history": []}
    base.update(kw)
    return base


def _obs(values, time="18:30", day="2026-11-25"):
    return improve.observations(perf([th(i, day, time=time, views=v) for i, v in enumerate(values)]), {}, None)


def test_judge_keep_stop_extend():
    it = _item()
    assert improve.judge(it, _obs([6, 6, 6, 6, 6]), D)["decision"] == "続ける" and it["status"] == "続ける"
    it = _item()
    assert improve.judge(it, _obs([2, 2, 2, 2, 2]), D)["decision"] == "やめる" and it["status"] == "やめる"
    it = _item()
    e = improve.judge(it, _obs([9, 9]), D)                       # 5件に届かない
    assert e["decision"] == "延長" and it["status"] == "試し中" and it["judge_on"] == "2026-12-13"
    it = _item()
    assert improve.judge(it, _obs([4, 4, 4, 4, 4.2]), D)["decision"] == "延長"   # 差が小さい
    it = _item(history=[{"decision": "延長"}, {"decision": "延長"}])
    e = improve.judge(it, _obs([9]), D)
    assert e["decision"] == "やめる" and "延長しても" in e["reason"]


def _cfg():
    return common.config()


def test_validate_recomputes_evidence_and_blocks_facts():
    obs = _obs([3, 4, 5], time="18:30") + _obs([10, 12], time="22:30")
    ok, why = improve.validate({"title": "18:30を具体化", "channel": "threads", "dim": "time", "value": "18:30",
                                "change": "帰り道にできるひと工夫を1つ入れる", "metric": "views", "checkpoint": "24h",
                                "evidence": "18:30は平均4"}, obs, _cfg(), [])
    assert why is None and ok["baseline"] == {"value": 4.0, "n": 3}
    assert "平均 4（3件）" in ok["evidence"]["numbers"] and "全体 平均 6.8（5件）" in ok["evidence"]["numbers"]
    bad = {"channel": "threads", "dim": "time", "value": "18:30", "metric": "views", "checkpoint": "24h"}
    for change in ("初回2,980円と書く", "1日の投稿を12本に増やす", "肩こりが治ると書く", "業界歴35年を書く"):
        assert improve.validate(dict(bad, change=change), obs, _cfg(), [])[0] is None, change
    assert "少なすぎ" in improve.validate(dict(bad, value="22:30", change="呼吸の手順を書く"), obs, _cfg(), [])[1]
    assert improve.validate(dict(bad, metric="followers", change="x"), obs, _cfg(), [])[0] is None
    move = dict(bad, change="昼に動かす", slot_move={"from": "21:00", "to": "12:30"})
    assert improve.validate(move, obs, _cfg(), [])[0]["slot_move"] == {"from": "21:00", "to": "12:30"}
    assert improve.validate(dict(move, slot_move={"from": "9:99", "to": "12:30"}), obs, _cfg(), [])[0] is None


def _write(sandbox, name, obj):
    (sandbox.data / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_meeting_records_and_mails(sandbox, monkeypatch):
    posts = [th(i, "2026-11-25", time="18:30", views=v) for i, v in enumerate([6, 6, 6, 6, 6])]
    posts += [th(10 + i, "2026-11-20", time="22:30", views=v) for i, v in enumerate([12, 9, 11])]
    _write(sandbox, "performance.json", {"posts": posts, "fetch_status": {
        "instagram": {"ok": 0, "failed": 3, "reasons": ["insights: HTTP 400 code=10"]}}})
    _write(sandbox, "gbp_daily.json", {"status": {"ok": False, "reason": "APIが有効になっていません"}})
    _write(sandbox, "improvements.json", {"items": [_item()]})
    sandbox.put_queue("week-2026-12-07.json", [{"id": "threads-1207-830", "status": "pending", "text": "予約中"}])
    before = (sandbox.data / "queue" / "week-2026-12-07.json").read_text()
    monkeypatch.setattr(improve, "ask_claude", lambda cfg, table, active: [
        {"title": "22:30は呼吸の手順", "channel": "threads", "dim": "time", "value": "22:30",
         "change": "22:30は寝る前の呼吸の手順を2〜3行で書く", "metric": "views", "checkpoint": "24h",
         "evidence": "22:30は平均10.7"},
        {"title": "料金", "channel": "threads", "dim": "all", "value": "全体", "change": "料金を書く",
         "metric": "views", "checkpoint": "24h"}])
    r = improve.main(today=D, use_claude=True)
    saved = sandbox.read("improvements.json")["items"]
    assert [x["status"] for x in saved] == ["続ける", "試し中"]
    new = saved[1]
    assert new["judge_on"] == "2026-12-20" and new["baseline"] == {"value": 10.67, "n": 3}
    assert len(r["rejected"]) == 1
    learn = sandbox.learn.read_text(encoding="utf-8")
    assert "判定「続ける」" in learn and "試し中: 22:30は寝る前" in learn
    subj, body = sandbox.mails[-1]
    assert subj == "毎週の改善会議"
    for head in ("■ 先週の改善の判定", "■ 今週の改善", "■ 数字が取れなかった媒体と理由"):
        assert head in body
    assert "code=10" in body and "APIが有効" in body and "ホットペッパー" in body and "LINE" in body
    assert (sandbox.data / "queue" / "week-2026-12-07.json").read_text() == before   # 予約中の投稿は触らない


def test_meeting_says_when_data_is_too_little(sandbox):
    _write(sandbox, "performance.json", {"posts": []})
    r = improve.main(today=D, use_claude=True)
    assert "そろった数字がまだない" in r["note"] and "そろった数字がまだない" in sandbox.mails[-1][1]


def test_generate_uses_only_active_rules(sandbox):
    _write(sandbox, "improvements.json", {"items": [
        _item(status="続ける", change="帰り道のひと工夫を入れる", evidence={"numbers": "平均 4.0（6件）"}),
        _item(id="imp-2", status="やめる", change="使わない案", evidence={"numbers": "x"}),
        _item(id="imp-3", channel="instagram", status="試し中", change="インスタの案", evidence={"numbers": "y"})]})
    blk = generate.improvement_rules_block("threads")
    assert "帰り道のひと工夫" in blk and "使わない案" not in blk and "インスタの案" not in blk
    assert "法規ルールと店舗情報が常に優先" in blk
    assert generate.improvement_rules_block("gbp") == ""


def test_slot_move_stays_in_same_day_and_keeps_count():
    mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    slots = [("instagram", mon, "9:00"), ("instagram", tue, "9:00"), ("threads", mon, "8:30"), ("threads", mon, "12:30")]
    rules = [{"channel": "instagram", "slot_move": {"from": "9:00", "to": "12:30"}},
             {"channel": "threads", "slot_move": {"from": "8:30", "to": "12:30"}}]   # 同じ日の同じ時刻は重ねない
    out = generate.apply_slot_moves(slots, rules)
    assert len(out) == len(slots)
    assert ("instagram", mon, "12:30") in out and ("instagram", tue, "12:30") in out
    assert ("threads", mon, "8:30") in out
    assert sorted(d for _, d, _ in out) == sorted(d for _, d, _ in slots)
