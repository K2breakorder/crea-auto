"""Threads投稿の5点チェック（院長の指示 2026-12-06）
1. 1行目で、誰に何の話か分かる（40字以内）
2. 3〜5行ごとに空行（空行なしで6行以上続けない）
3. 最後が問いかけ（「？」）で終わる（追加投稿12:30・20:00は逆に、問いかけで終えない。2026-12-30 院長の指示）。末尾のハッシュタグ・URL・「📍…」の行は数えない
4. 500文字以内
5. AIっぽい言い回しが残っていない
法規チェック（compliance.py）とは別。こちらは「読まれる型」のチェックで、合わなければAIで直す（保留にはしない）。
"""
import re

AI_WORDS = ["することができます", "さまざまな", "様々な", "いかがでしたか", "重要です", "ことが重要", "と言えるでしょう",
            "ではないでしょうか", "について解説", "ご紹介します", "していきましょう", "徹底解説", "—", "――", "**", "##"]
TRAIL = re.compile(r"^\s*(#\S+(\s+#\S+)*|▶.*|▼.*|https?://\S+|📍.*)\s*$")

RULES = """## Threads投稿の5点チェック（すべて満たす）
1. 1行目で、誰に何の話か分かる（40字以内）
2. 3〜5行ごとに空行を入れる（空行なしで6行以上続けない）
3. 本文の最後の行は問いかけ（「？」で終える）。ハッシュタグ・URLの行は、その問いかけの後に置く
4. 500文字以内
5. AIっぽい言い回しを使わない（〜することができます、さまざまな、いかがでしたか、重要です、ではないでしょうか、ご紹介します、ダッシュ記号、マークダウン記号など）"""


# 追加投稿（12:30・20:00）だけのルール（院長の指示 2026-12-30）：問いかけで終えず、短い静かな締めにする
# 24時間後の閲覧で、問いかけ終わりが2週続けて静かな締めを下回ったため（knowledge/improvements.md のルール2）
EXTRA_RULES = "\n".join(
    "3. 本文の最後は問いかけにしない（「？」「〜ませんか」「〜ですか」で終えない）。地域名を入れた短い静かな一文で締める（例：「三島の冬の夜、のびるところまでで十分。」）"
    if ln.startswith("3. ") else "4. 本文は80〜150字（150字を超えない）" if ln.startswith("4. ") else ln for ln in RULES.split("\n"))
ASKING = re.compile(r"([？?]|(ません|です|ます|でしょう)か)[。」]*$")


def body_of(text: str) -> str:
    """末尾のハッシュタグ・URL・📍の行を外した本文"""
    ls = text.rstrip().split("\n")
    k = len(ls)
    while k > 0 and (TRAIL.match(ls[k - 1]) or not ls[k - 1].strip()):
        k -= 1
    return "\n".join(ls[:k]).rstrip()


def check(text: str, extra: bool = False) -> list[str]:
    """extra=True は追加投稿（12:30・20:00）：最後が問いかけなら直す対象にする"""
    body = body_of(text)
    lines = body.strip().split("\n") if body.strip() else [""]
    out = []
    if len(lines[0]) > 40:
        out.append("1行目が40字を超えている")
    run = 0
    for ln in lines:
        run = run + 1 if ln.strip() else 0
        if run > 5:
            out.append("空行なしで6行以上続いている")
            break
    if extra:
        if ASKING.search(lines[-1].strip()):
            out.append("最後が問いかけで終わっている")
    elif not re.search(r"[？?]」?$", lines[-1].strip()):
        out.append("最後が問いかけで終わっていない")
    if extra and len(body) > 150:  # 150字以下は平均6.1閲覧、151字以上は2.7（improvements.md ルール2。院長の指示 2026-12-30）
        out.append(f"{len(body)}文字（150字超）")
    if len(text) > 500:
        out.append(f"{len(text)}文字（500字超）")
    hit = [w for w in AI_WORDS if w in body]
    if hit:
        out.append("AIっぽい表現: " + "、".join(hit))
    return out


def fix_prompt(text: str, issues: list[str], extra: bool = False) -> str:
    if extra:
        rules, hint = EXTRA_RULES, "「最後が問いかけ」だけなら、最後の問いかけの行を短い静かな締めの一文に置きかえるだけにする。地域名は必ず1つ残す。「150字超」なら、場面の説明を削って80〜150字に縮める（ケアの手順は残す）。"
    else:
        rules, hint = RULES, "足りないのが「最後の問いかけ」だけなら、本文の最後に読者に問いかける1行を足すだけにする。"
    return f"""次のThreads投稿を、意味と口調を保ったまま5点チェックに合うよう最小限だけ直してください。
{hint}
直すべき点: {"／".join(issues)}
{rules}
広告規制（効果の断定・比較・体験談・病名）に触れる表現は増やさない。書き直した本文だけを出力（説明不要）。

---
{text}"""


# ---- 2連投稿（本投稿・21:00）のチェック（2026-12-11 院長の指示）----
# 過去30日で閲覧数が多かった上位5本（88〜196閲覧）は、すべて「1本目を言い切らずに止める東洋医学の2連投稿」だった。
# 2連の本投稿は「最後を問いかけで終える」ルールを外して検証する（追加投稿も 2026-12-30 から問いかけなし：EXTRA_RULES）。
CHAIN_RULES = """## 2連投稿（本投稿）のルール
1. 1本目（text）は40字以内の1〜2文。「東洋医学では、〜と考えます。」のような、続きが気になる知識の入口で止める。答えは1本目に書かない
2. 2本目（reply）で続きを書く。300字以内。話し言葉で短く改行し、暮らしでできる養生を1つ入れる
3. 2本目の最後は「※伝統的な見方です。」で締める（問いかけは付けない）
4. 地域名・院名・URL・予約案内は書かない（地域名は公開時に自動で最後に付く）
5. AIっぽい言い回しを使わない（〜することができます、さまざまな、いかがでしたか、重要です、ではないでしょうか、ご紹介します、ダッシュ記号、マークダウン記号など）"""


def check_chain(text: str, reply: str) -> list[str]:
    out = []
    if not reply.strip():
        out.append("2本目（reply）がない")
    if len(text.strip()) > 40:
        out.append("1本目が40字を超えている")
    if len(reply) > 450:
        out.append(f"2本目が{len(reply)}文字（450字超）")
    hit = [w for w in AI_WORDS if w in text + reply]
    if hit:
        out.append("AIっぽい表現: " + "、".join(hit))
    return out
