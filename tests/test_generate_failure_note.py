from crea.generate import failure_note


def test_failure_note_explains_credit():
    n = failure_note(["[threads] 1回目失敗: 400 Your credit balance is too low to access the Anthropic API."])
    assert n.startswith("Anthropic API の残高") and "毎週の投稿づくり" in n


def test_failure_note_plain_errors_kept():
    assert failure_note(["x", "y"]) == "x\ny"
