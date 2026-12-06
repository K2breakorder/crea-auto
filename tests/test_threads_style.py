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
