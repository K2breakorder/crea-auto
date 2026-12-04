"""毎週の「改善会議」（毎週の生成の直前に実行）

1. 前回までの改善を判定する（コードで数字を比べる。Claudeには判定させない）
   指標が良くなれば「続ける」、悪くなれば「やめる」、データ不足・差が小さいときは「延長」
2. 媒体ごと・型ごと（Threadsの A/B/C/D、時間帯、テーマの種類、1行目の書き方）に集計する
   比べるのは、同じ経過時間（24時間後・72時間後・7日後）の値どうしだけ
3. 集計表を Claude に渡し、数字の根拠つきで「変える内容」を最大3つ出してもらう。
   根拠の数字はコードで計算し直して残す。法規（compliance.py）や店舗の事実（config.yaml）に触れる案は捨てる
4. data/improvements.json と knowledge/learnings.md に残し、メールで知らせる
"""
import datetime as dt
import json
import os
import re
from statistics import mean

from .common import DATA, ROOT, DRY_RUN, config, load_json, save_json, notify, now
from . import compliance

IMPROVEMENTS = DATA / "improvements.json"
LEARNINGS = ROOT / "knowledge" / "learnings.md"
MAX_NEW = 3
MIN_GROUP_N = 3          # 1つの型の件数がこれ未満なら、案の根拠にしない
MIN_AFTER_N = {"threads": 5, "instagram": 3, "gbp": 3}
MARGIN = 0.10            # ±10% 以内は「差が小さい」
MAX_EXTENSIONS = 3
JUDGE_AFTER_DAYS = 14

# 媒体ごとに比べてよい指標・経過時間・型
ALLOWED = {
    "threads": {"metrics": ["views", "likes", "replies", "reposts"], "checkpoints": ["24h", "72h", "7d"],
                "dims": ["all", "stage", "time", "theme_type", "first_line_style"]},
    "instagram": {"metrics": ["reach", "likes", "comments", "saved", "shares", "views"],
                  "checkpoints": ["24h", "72h", "7d"], "dims": ["all", "time", "theme_type", "first_line_style"]},
    "gbp": {"metrics": ["impressions", "calls", "directions", "website"], "checkpoints": ["window"],
            "dims": ["all", "kind"]},
}
# 改善ルールで変えてはいけないもの（事実・料金・実績・投稿の本数・法規）
FORBIDDEN = re.compile(r"\d+\s*円|料金|価格|割引|無料|クーポン|実績|\d+\s*(名|人)|業界歴|\d+\s*年|資格|住所|電話|営業時間|"
                       r"No\.?\s*1|日本一|保証|投稿数|本数|\d+\s*本|法規|compliance|config", re.I)
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


# ---------------- 型に分ける ----------------
BODY = "肩|首|腰|背中|足|脚|膝|ひざ|頭|顔|目|お腹|胃|腸|手|腕|股関節|骨盤|からだ|体"
SCENE = "朝|昼|夕方|夜|寝る前|起き|帰り|通勤|仕事|デスク|休み|午後|週末|雨|寒"
THEMES = [("セルフケア", "セルフケア|ストレッチ|呼吸|手順|保存|温め|まわし|ほぐし"),
          ("からだの仕組み", "仕組み|なぜ|理由|たとえ|つながり|関係"),
          ("思い込みを崩す", "思い込み|年齢のせい|我慢|どうせ|仕方ない"),
          ("Q&A", "質問|Q&A|Ｑ|Q\\."),
          ("共感", "おつかれ|お疲れ|頑張|心の声|しんどい|つらい"),
          ("予告・誘導", "明日|予告|LINE|コメント")]


def norm_time(s):
    try:
        h, m = s[11:16].split(":")
        return f"{int(h)}:{m}"
    except Exception:
        return None


def theme_type(p):
    text = f"{p.get('topic') or ''} {p.get('first_line') or ''}"
    for name, pat in THEMES:
        if re.search(pat, text):
            return name
    return "その他"


def first_line_style(line):
    line = (line or "").strip()
    q = bool(re.search(r"[？?]$|ませんか|ですか|ないですか|でしょうか", line))
    body = bool(re.search(BODY, line))
    scene = bool(re.search(SCENE, line))
    if line.startswith("【"):
        return "【見出し】"
    if body and scene:
        return "体の場所＋場面"
    if q and body:
        return "体の場所＋問いかけ"
    if q:
        return "問いかけ"
    if body:
        return "体の場所"
    if re.search("おつかれ|お疲れ|頑張", line):
        return "ねぎらい"
    return "その他"


def threads_stage(p, cfg):
    if p.get("channel") != "threads":
        return None
    if p.get("kind") == "extra":
        return "追加投稿"
    plan = ["A", "B", "C", "A", "B", "C", "D"]
    try:
        return plan[dt.date.fromisoformat(p["scheduled_at"][:10]).weekday()]
    except Exception:
        return None


def features(p, cfg):
    return {"all": "全体", "stage": threads_stage(p, cfg), "time": norm_time(p.get("scheduled_at") or ""),
            "theme_type": theme_type(p), "first_line_style": first_line_style(p.get("first_line"))}


# ---------------- 数字を集める ----------------
def observations(perf, gbp, cfg):
    """比べられる値の一覧。1件 = 1投稿の、ある経過時間の値。"""
    obs = []
    for p in perf.get("posts", []):
        f = features(p, cfg)
        for cp, vals in (p.get("checkpoints") or {}).items():
            obs.append({"channel": p["channel"], "checkpoint": cp, "id": p["id"],
                        "posted": (p.get("posted_at") or "")[:10], "values": vals, **f})
    for pid, w in (gbp.get("post_windows") or {}).items():
        if not w.get("complete"):
            continue
        after = [d for d in w["days"] if d["offset"] >= 0]
        vals = {k: round(mean(d.get(k, 0) for d in after), 1) for k in ("impressions", "calls", "directions", "website")}
        obs.append({"channel": "gbp", "checkpoint": "window", "id": pid, "posted": w["date"], "values": vals,
                    "all": "全体", "kind": w.get("kind")})
    return obs


def agg(obs, channel, metric, checkpoint, dim="all", value="全体", since=None, until=None):
    xs = [o["values"].get(metric) for o in obs
          if o["channel"] == channel and o["checkpoint"] == checkpoint and o.get(dim) == value
          and (since is None or o["posted"] >= since) and (until is None or o["posted"] < until)
          and isinstance(o["values"].get(metric), (int, float))]
    return (round(mean(xs), 2) if xs else None), len(xs)


def tables(obs):
    """Claudeに渡す集計表（媒体 × 経過時間 × 型）。"""
    lines = []
    for ch, a in ALLOWED.items():
        for cp in a["checkpoints"]:
            rows = [o for o in obs if o["channel"] == ch and o["checkpoint"] == cp]
            if not rows:
                continue
            lines.append(f"### {ch}（{cp}の値・{len(rows)}件）")
            for dim in a["dims"]:
                groups = sorted({o.get(dim) for o in rows if o.get(dim)})
                for g in groups:
                    parts = []
                    for m in a["metrics"]:
                        v, n = agg(obs, ch, m, cp, dim, g)
                        if v is not None:
                            parts.append(f"{m}={v}")
                    n = len([o for o in rows if o.get(dim) == g])
                    if parts:
                        lines.append(f"- {dim}={g}（{n}件）: " + ", ".join(parts))
    return "\n".join(lines) or "（同じ経過時間でそろった数字がまだありません）"


# ---------------- 判定 ----------------
def judge(item, obs, today):
    m = item["metric"]
    after, n = agg(obs, item["channel"], m["name"], m["checkpoint"], item["dim"], item["value"],
                   since=item["started"], until=None)
    base = item["baseline"]["value"]
    need = MIN_AFTER_N.get(item["channel"], 3)
    ext = sum(1 for h in item.get("history", []) if h["decision"] == "延長")
    if n < need or after is None or base in (None, 0):
        decision = "延長"
        reason = f"変更後の数字が{n}件で、判断に必要な{need}件に届きません"
    else:
        change = (after - base) / base
        if change >= MARGIN:
            decision, reason = "続ける", f"{m['name']}（{m['checkpoint']}）が {base} → {after}（{change:+.0%}、{n}件）"
        elif change <= -MARGIN:
            decision, reason = "やめる", f"{m['name']}（{m['checkpoint']}）が {base} → {after}（{change:+.0%}、{n}件）"
        else:
            decision, reason = "延長", f"差が小さく判断できません（{base} → {after}、{change:+.0%}、{n}件）"
    if decision == "延長" and ext + 1 >= MAX_EXTENSIONS:
        decision, reason = "やめる", reason + f"。{MAX_EXTENSIONS}回延長しても判断できないため、いったん外します"
    entry = {"date": today.isoformat(), "decision": decision, "reason": reason,
             "after": {"value": after, "n": n}}
    item.setdefault("history", []).append(entry)
    if decision == "延長":
        item["judge_on"] = (today + dt.timedelta(days=7)).isoformat()
    else:
        item["status"] = decision
    return entry


# ---------------- 新しい改善案 ----------------
def validate(prop, obs, cfg, active):
    """案を確かめる。問題があれば (None, 理由)。根拠の数字はここで計算し直す。"""
    ch = prop.get("channel")
    a = ALLOWED.get(ch)
    if not a or not cfg["channels"].get(ch, {}).get("enabled"):
        return None, f"媒体 {ch} は対象外"
    m = {"name": prop.get("metric"), "checkpoint": prop.get("checkpoint")}
    if m["name"] not in a["metrics"] or m["checkpoint"] not in a["checkpoints"]:
        return None, f"指標 {m} はこの媒体で比べられません"
    dim, value = prop.get("dim") or "all", prop.get("value") or "全体"
    if dim not in a["dims"]:
        return None, f"型 {dim} はこの媒体で使えません"
    change = (prop.get("change") or "").strip()
    if not change:
        return None, "変える内容が空"
    if compliance.check(change, ch) or FORBIDDEN.search(change):
        return None, "法規・事実・料金・本数に触れるため不採用"
    if any(x["channel"] == ch and x["dim"] == dim and x["value"] == value for x in active):
        return None, "同じ型の改善がすでに試し中"
    base, n = agg(obs, ch, m["name"], m["checkpoint"], dim, value)
    all_v, all_n = agg(obs, ch, m["name"], m["checkpoint"])
    if base is None or n < MIN_GROUP_N:
        return None, f"根拠の件数が{n}件で少なすぎる"
    move = prop.get("slot_move")
    if move:
        slots = [s["time"] for s in cfg["channels"][ch].get("slots", [])]
        if move.get("from") not in slots or not TIME_RE.match(move.get("to") or ""):
            return None, "時間帯の移動先が正しくない"
        move = {"from": move["from"], "to": move["to"]}   # 同じ日の中だけ動かす（曜日は変えない）
    return {"title": (prop.get("title") or change)[:60], "channel": ch, "dim": dim, "value": value,
            "change": change, "metric": m, "slot_move": move,
            "baseline": {"value": base, "n": n},
            "evidence": {"claude": (prop.get("evidence") or "")[:300],
                         "numbers": f"{ch} の {dim}={value}: {m['name']}（{m['checkpoint']}）平均 {base}（{n}件）"
                                    f"／{ch}全体 平均 {all_v}（{all_n}件）"}}, None


def ask_claude(cfg, table, active):
    from .generate import call_claude, parse_json
    act = "\n".join(f"- [{x['status']}] {x['channel']} {x['dim']}={x['value']}: {x['change']}" for x in active) or "なし"
    prompt = f"""あなたはCreaの集客の改善担当です。下の集計表だけを根拠に、来週の投稿で「変える内容」を最大{MAX_NEW}つ出してください。

<集計表>（同じ経過時間の値どうしで集計済み。dim=型の種類、件数が少ない型は偶然の差かもしれません）
{table}
</集計表>

今試している改善（同じ型は出さない）:
{act}

守ること:
- 根拠は集計表の数字だけ。表にない数字や、断定（「必ず伸びる」など）は書かない
- 件数が{MIN_GROUP_N}件未満の型は根拠にしない。数字が少なすぎるなら items を空にする
- 変えてよいのは、書き方（1行目の型・テーマの種類・構成・言葉の選び方）と、同じ日の中での投稿時刻だけ
- 投稿の本数、曜日、料金・実績・経歴・資格・住所などの事実、広告の法規ルールは変えない・触れない
- 時刻を動かすときは slot_move に {{"from": "今の時刻", "to": "新しい時刻"}}（その媒体の今の投稿枠の時刻から）
- dim は all / stage / time / theme_type / first_line_style / kind のどれか、value は表にある値

JSONだけで答える:
{{"items": [{{"title": "短い名前", "channel": "threads", "dim": "time", "value": "18:30",
  "change": "書き手への具体的な指示（1〜2文）", "metric": "views", "checkpoint": "24h",
  "evidence": "表の数字を引いた根拠（1文）", "slot_move": null}}]}}"""
    return parse_json(call_claude(prompt, cfg["ai"]["model"], max_tokens=3000)).get("items", [])[:MAX_NEW]


# ---------------- 数字が取れなかった媒体 ----------------
def missing_channels(cfg, perf, gbp, obs):
    out = []
    st = perf.get("fetch_status") or {}
    for ch in ("instagram", "threads"):
        if not cfg["channels"].get(ch, {}).get("enabled"):
            continue
        e = st.get(ch) or {}
        if e.get("reasons"):
            out.append(f"{ch}: 一部または全部の数字が取れていません → " + " / ".join(e["reasons"][:3]))
        elif not [o for o in obs if o["channel"] == ch]:
            out.append(f"{ch}: 同じ経過時間でそろった数字がまだありません（24時間後の記録が始まったばかり）")
    gs = gbp.get("status") or {}
    if cfg["channels"].get("gbp", {}).get("enabled"):
        if gs.get("ok") is False:
            out.append(f"Googleマップ: {gs.get('reason')}")
        elif not gs:
            out.append("Googleマップ: まだ一度も取りにいっていません（毎日の反応集めから記録が始まります）")
        out.append("Googleマップ: 投稿ごとの数字はAPIにないため、店舗全体の日別の数字を投稿日の前後で比べています")
    if cfg["channels"].get("hpb_blog", {}).get("enabled"):
        out.append("ホットペッパー: APIがないため自動では数字を取れません（SALON BOARDで確認）")
    if cfg["channels"].get("ameblo", {}).get("enabled"):
        out.append("アメブロ: APIがないため自動では数字を取れません（アメブロの管理画面で確認）")
    if cfg["channels"].get("line_broadcast", {}).get("enabled"):
        out.append("LINE: 配信ごとの数字（開封・クリック）はまだ取りにいっていません")
    return out


def append_learnings(lines):
    if not lines:
        return
    txt = LEARNINGS.read_text(encoding="utf-8") if LEARNINGS.exists() else ""
    LEARNINGS.write_text(txt.rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")


def active_rules(channel=None):
    """生成に使う改善ルール（続ける・試し中）。"""
    data = load_json(IMPROVEMENTS, {"items": []})
    return [x for x in data.get("items", []) if x.get("status") in ("試し中", "続ける")
            and (channel is None or x.get("channel") == channel)]


def main(today=None, use_claude=None):
    cfg = config()
    today = today or now().date()
    perf = load_json(DATA / "performance.json", {"posts": []})
    gbp = load_json(DATA / "gbp_daily.json", {})
    data = load_json(IMPROVEMENTS, {"items": []})
    items = data.setdefault("items", [])
    obs = observations(perf, gbp, cfg)
    learn = []

    # 1) 前回の改善を判定
    judged = []
    for it in items:
        if it.get("status") == "試し中" and it.get("judge_on", "9999") <= today.isoformat():
            e = judge(it, obs, today)
            judged.append((it, e))
            learn.append(f"- {today} [改善会議・{it['channel']}] 判定「{e['decision']}」: {it['change']} ／ {e['reason']}")

    # 2) 集計して、3) 新しい改善案
    table = tables(obs)
    active = [x for x in items if x.get("status") in ("試し中", "続ける")]
    new, rejected, note = [], [], ""
    if use_claude is None:
        use_claude = bool(os.environ.get("ANTHROPIC_API_KEY")) and not DRY_RUN
    if not obs:
        note = "同じ経過時間でそろった数字がまだないため、今週は新しい改善を出しませんでした。"
    elif not use_claude:
        note = "Claude の鍵がないため、新しい改善は出していません（判定だけ行いました）。"
    else:
        try:
            props = ask_claude(cfg, table, active)
        except Exception as e:
            props, note = [], f"改善案の作成に失敗しました（{e.__class__.__name__}）。判定だけ行いました。"
        for p in props:
            ok, why = validate(p, obs, cfg, active + new)
            if ok:
                n = len(items) + len(new) + 1
                ok.update(id=f"imp-{today:%Y%m%d}-{n}", created=today.isoformat(), started=today.isoformat(),
                          status="試し中", judge_on=(today + dt.timedelta(days=JUDGE_AFTER_DAYS)).isoformat(),
                          history=[])
                new.append(ok)
                learn.append(f"- {today} [改善会議・{ok['channel']}] 試し中: {ok['change']} ／ 根拠: "
                             f"{ok['evidence']['numbers']} ／ 測る: {ok['metric']['name']}（{ok['metric']['checkpoint']}）"
                             f" ／ 判定日 {ok['judge_on']}")
            else:
                rejected.append(f"{p.get('title') or p.get('change')}: {why}")
        if props and not new and not note:
            note = "出た案はどれも根拠の数字が足りないか、ルールに触れるため採用しませんでした。"
    items += new
    data["updated_at"] = now().isoformat()
    save_json(IMPROVEMENTS, data)
    append_learnings(learn)

    # 4) メール
    body = ["■ 先週の改善の判定"]
    body += [f"- 【{e['decision']}】{it['change']}\n  {e['reason']}" for it, e in judged] or ["- 判定日を迎えた改善はありません"]
    body += ["", "■ 今週の改善（来週の投稿に反映します）"]
    body += [f"- {x['change']}\n  根拠: {x['evidence']['numbers']}\n  測る: {x['metric']['name']}（{x['metric']['checkpoint']}）"
             f" ／ 判定日: {x['judge_on']}" + (f"\n  時刻: {x['slot_move']['from']} → {x['slot_move']['to']}（同じ日の中）"
                                              if x.get("slot_move") else "") for x in new] or [f"- なし。{note}"]
    keep = [x for x in active if x.get("status") == "続ける"]
    if keep:
        body += ["", "■ 続けている改善"] + [f"- {x['change']}" for x in keep]
    if rejected:
        body += ["", "■ 採用しなかった案"] + [f"- {r}" for r in rejected]
    body += ["", "■ 数字が取れなかった媒体と理由"] + [f"- {m}" for m in missing_channels(cfg, perf, gbp, obs)]
    body += ["", "※件数が少ない型の差は偶然のこともあります。判定は「傾向」として読んでください。"]
    notify("毎週の改善会議", "\n".join(body))
    return {"judged": judged, "new": new, "rejected": rejected, "note": note, "body": "\n".join(body)}


if __name__ == "__main__":
    main()
