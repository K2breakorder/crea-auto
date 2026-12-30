from crea import threads_style as s

def test_question_ending_ok_with_hashtag_and_url():
    t = "肩が重い朝の話。\n\nほぐしてから出かけましょう。\n\n今朝の肩はどうですか？\n\n▶ https://lin.ee/x\n#三島"
    assert s.check(t) == []

def test_missing_question():
    assert "最後が問いかけで終わっていない" in s.check("肩が重い朝の話。\n\nまた明日。\n#三島")

def test_long_block_and_length():
    t = "1行目\n" + "\n".join(["行"] * 7) + "\n\nどうですか？"
    assert "空行なしで6行以上続いている" in s.check(t)
    assert any("500字超" in i for i in s.check("あ" * 501 + "？"))


def test_extra_posts_must_not_end_with_question():
    ok = "布団に入ったら、足首をゆっくり回す。\n\n三島の静かな夜に。"
    assert s.check(ok, extra=True) == []
    for end in ("三島の夜、試してみませんか？", "三島の夜、足は冷えていませんか。"):
        assert s.check("足首を回す。\n\n" + end, extra=True) == ["最後が問いかけで終わっている"]
    # 追加投稿以外は今までどおり
    assert "最後が問いかけで終わっていない" in s.check(ok)


def test_extra_prompts_do_not_ask_for_a_question(monkeypatch):
    import datetime as dt
    from crea import threads_extra as x
    from crea.common import config
    assert "問いかけにしない" in s.EXTRA_RULES and "（「？」で終える）" not in s.EXTRA_RULES
    p = x._prompt(config(), {"text": "a", "reply": "b"}, dt.date(2027, 1, 2), "")
    assert s.EXTRA_RULES in p and s.RULES not in p
    f = s.fix_prompt("a", ["最後が問いかけで終わっている"], extra=True)
    assert s.EXTRA_RULES in f and "1行を足すだけ" not in f
    assert s.RULES in s.fix_prompt("a", ["x"]) and "1行を足すだけ" in s.fix_prompt("a", ["x"])


def test_extra_posts_are_150_chars_or_less():
    from crea import threads_extra as x
    end = "\n\n三島の静かな夜に。"
    assert s.check("あ" * 30 + "\n\n" + "い" * (150 - 32 - len(end)) + end, extra=True) == []
    long = "あ" * 30 + "\n\n" + "い" * 150 + end
    assert any("150字超" in i for i in s.check(long, extra=True))
    assert not any("150字超" in i for i in s.check(long))
    assert "80〜150字" in s.EXTRA_RULES and "500文字" not in s.EXTRA_RULES
    assert all("80〜150字" in role for _, _, role in x.EXTRA)
