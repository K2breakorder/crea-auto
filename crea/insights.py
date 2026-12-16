"""投稿の反応を集めて data/performance.json に記録する。

- 全体の更新は1日1回（毎日の反応集め daily-insights.yml）。同じ日の2回目は何もしない（FORCE=1 で強制）
- 投稿ごとに「24時間後」「72時間後」「7日後」の値を checkpoints に残す（比べるときは同じ経過時間どうし）
  30分ごとの予約投稿（publish.py）からは capture_due() で、その時刻を過ぎた投稿だけを取りにいく
- 取得に失敗したら黙って捨てず、理由を performance.json の fetch_status に残し、新しい理由はメールで知らせる
"""
import datetime as dt
import os
import requests
from .common import DATA, DRY_RUN, all_queue_items, save_json, load_json, notify, now

IG_VER = os.environ.get("IG_API_VERSION", "v23.0")
# システムユーザートークン（Facebookログイン）は graph.facebook.com。Instagramログインのトークンなら graph.instagram.com
IG_HOST = os.environ.get("IG_API_HOST") or "graph.facebook.com"
TH_BASE = "https://graph.threads.net/v1.0"
PERF = DATA / "performance.json"

# 画像（FEED）投稿で今のAPIが返す指標。impressions は廃止済みなので使わない
IG_METRICS = ["reach", "saved", "shares", "views", "total_interactions"]
IG_REEL_METRICS = ["ig_reels_avg_watch_time"]   # リールだけ：平均再生時間（ミリ秒）
IG_DIRECT_DAYS = 30   # 予約投稿を通さず出した投稿（リール等）を追いかける日数
TH_METRICS = ["views", "likes", "replies", "reposts"]   # これまで実際に取れていた4つ
CHECKPOINTS = [("24h", 24), ("72h", 72), ("7d", 168)]
# この時間を過ぎても取れなかった区切りは「取り損ね」として空けておく（別の経過時間の値を混ぜない）
CHECKPOINT_LIMIT = {"24h": 36, "72h": 96, "7d": 204}
# Facebookログインのトークンで投稿の数字を読むのに必要な権限
IG_INSIGHT_SCOPES = ["instagram_basic", "instagram_manage_insights", "pages_read_engagement"]


def _get(url, params, timeout=30):
    """(中身, エラー文)。エラーのときは中身が {}。トークンはエラー文に出さない。"""
    try:
        r = requests.get(url, params=params, timeout=timeout)
    except Exception as e:
        return {}, f"通信できませんでした（{e.__class__.__name__}）"
    try:
        body = r.json()
    except Exception:
        body = {}
    if r.ok:
        return body, None
    err = (body.get("error") or {}) if isinstance(body, dict) else {}
    msg = err.get("message") or (r.text or "")[:200]
    code = err.get("code")
    tok = params.get("access_token")
    if tok:
        msg = msg.replace(tok, "***")
    return {}, f"HTTP {r.status_code}" + (f" code={code}" if code else "") + f": {msg[:300]}"


# ---------------- Instagram ----------------
def ig_scope_hint(tok):
    """トークンに数字を読む権限があるかを調べ、足りないものを返す（わからなければ None）。"""
    d, err = _get(f"https://{IG_HOST}/{IG_VER}/debug_token", {"input_token": tok, "access_token": tok})
    if err:
        return None
    data = d.get("data") or {}
    have = set(data.get("scopes") or []) | {s.get("scope") for s in data.get("granular_scopes") or []}
    missing = [s for s in IG_INSIGHT_SCOPES if s not in have]
    return missing


def ig_metrics(mid, tok, reel=False):
    """(数字, スコア, エラーのリスト)"""
    errors = []
    wanted = IG_METRICS + (IG_REEL_METRICS if reel else [])
    d, err = _get(f"https://{IG_HOST}/{IG_VER}/{mid}", {"fields": "like_count,comments_count", "access_token": tok})
    if err:
        errors.append(f"いいね・コメント: {err}")
    m = {"likes": d.get("like_count", 0), "comments": d.get("comments_count", 0)}
    ins, err = _get(f"https://{IG_HOST}/{IG_VER}/{mid}/insights",
                    {"metric": ",".join(wanted), "access_token": tok})
    if err and "code=100" in err:
        # 投稿の種類で使えない指標が1つでもあると全部失敗するので、1つずつ取り直す
        got, errs = [], []
        for name in wanted:
            one, e1 = _get(f"https://{IG_HOST}/{IG_VER}/{mid}/insights", {"metric": name, "access_token": tok})
            if e1:
                errs.append(f"{name}: {e1}")
            else:
                got += one.get("data", [])
        ins = {"data": got}
        err = "; ".join(errs) if errs and not got else None
        if errs and got:
            errors.append("一部の指標が取れません: " + "; ".join(errs))
    if err:
        errors.append(f"insights: {err}")
    for x in ins.get("data", []):
        m[x["name"]] = (x.get("values") or [{}])[0].get("value", 0)
    score = (m.get("reach", 0) * 0.01 + m["likes"] + m["comments"] * 3
             + m.get("saved", 0) * 5 + m.get("shares", 0) * 5)
    return m, round(score, 1), errors


def ig_account_id(tok):
    """InstagramアカウントのID。IG_USER_ID が無ければトークンの許可情報から取り出す（分からなければ None）。"""
    if os.environ.get("IG_USER_ID"):
        return os.environ["IG_USER_ID"]
    d, err = _get(f"https://{IG_HOST}/{IG_VER}/debug_token", {"input_token": tok, "access_token": tok})
    for sc in (d.get("data") or {}).get("granular_scopes") or []:
        if sc.get("scope") in ("instagram_content_publish", "instagram_basic") and sc.get("target_ids"):
            return sc["target_ids"][0]
    return None


def ig_recent_media(tok):
    """アカウントに今ある最近の投稿。(一覧, 読めたか)。手で出したリールもここに入る。"""
    iid = ig_account_id(tok)
    if not iid:
        return [], False
    d, err = _get(f"https://{IG_HOST}/{IG_VER}/{iid}/media",
                  {"fields": "id,caption,timestamp,media_type,media_product_type", "limit": 50, "access_token": tok})
    media = d.get("data") or []
    return media, not err and bool(media)


def ig_direct_items(media, known, t):
    """予約投稿の仕組みを通さずに出した投稿（リール等）を、集計用の形にする。"""
    for x in media:
        try:
            posted = dt.datetime.fromisoformat(x["timestamp"].replace("+0000", "+00:00")).astimezone(t.tzinfo)
        except Exception:
            continue
        if x["id"] in known or (t - posted).days >= IG_DIRECT_DAYS:
            continue
        text = x.get("caption") or ""
        reel = x.get("media_product_type") == "REELS"
        yield {"id": f"instagram-media-{x['id']}", "channel": "instagram", "text": text,
               "topic": ("リール：" if reel else "") + text.split("\n")[0][:40],
               "scheduled_at": posted.isoformat(), "posted_at": posted.isoformat(),
               "kind": "reel" if reel else "direct"}, x["id"]


def _is_gone(errs):
    return any("code=100" in e and "does not exist" in e for e in errs)


# ---------------- Threads ----------------
def threads_metrics(mid, tok):
    ins, err = _get(f"{TH_BASE}/{mid}/insights", {"metric": ",".join(TH_METRICS), "access_token": tok})
    m = {x["name"]: (x.get("values") or [{}])[0].get("value", 0) for x in ins.get("data", [])}
    score = m.get("views", 0) * 0.01 + m.get("likes", 0) + m.get("replies", 0) * 3 + m.get("reposts", 0) * 4
    return m, round(score, 1), ([f"insights: {err}"] if err else [])


# ---------------- 共通 ----------------
def _posted_items():
    for _, q in all_queue_items():
        for it in q.get("items", []):
            mid = (it.get("result") or {}).get("media_id")
            if it.get("status") == "posted" and mid and it.get("channel") in ("instagram", "threads"):
                yield it, mid


def _base_record(it):
    text = it.get("text") or ""
    return {"id": it["id"], "channel": it["channel"], "topic": it.get("topic"),
            "first_line": text.split("\n")[0][:60], "scheduled_at": it.get("scheduled_at"),
            "posted_at": it.get("posted_at"), "kind": it.get("kind") if it.get("kind") in ("reel", "direct") else ("extra" if it.get("extra_of") else "main"),
            "chars": len(text), "has_url": "http" in text}


def _hours_since(posted_at, t):
    try:
        return (t - dt.datetime.fromisoformat(posted_at)).total_seconds() / 3600
    except Exception:
        return None


def _fetch(it, mid, toks):
    if it["channel"] == "instagram":
        return ig_metrics(mid, toks["instagram"], reel=it.get("kind") == "reel")
    return threads_metrics(mid, toks["threads"])


def _tokens():
    return {"instagram": os.environ.get("IG_ACCESS_TOKEN"), "threads": os.environ.get("THREADS_ACCESS_TOKEN")}


def due_labels(h, cps):
    """今の経過時間 h で記録すべき区切り（まだ無く、時間の幅に入っているもの）。"""
    if h is None:
        return []
    return [lab for lab, need in CHECKPOINTS if need <= h < CHECKPOINT_LIMIT[lab] and lab not in (cps or {})]


def _stamp_checkpoints(rec, m, t):
    h = _hours_since(rec.get("posted_at"), t)
    labels = due_labels(h, rec.get("checkpoints"))
    cps = rec.setdefault("checkpoints", {})
    for label in labels:
        cps[label] = dict(m, elapsed_h=round(h, 1), at=t.isoformat())
    return bool(labels)


def _status_entry(status, ch):
    return status.setdefault(ch, {"ok": 0, "failed": 0, "reasons": []})


def _note_error(status, ch, errs):
    e = _status_entry(status, ch)
    for x in errs:
        if x not in e["reasons"] and len(e["reasons"]) < 5:
            e["reasons"].append(x)


def collect(t=None, only_due=False):
    """反応を集めて performance.json を更新する。only_due=True のときは区切りを過ぎた投稿だけ。"""
    t = t or now()
    perf = load_json(PERF, {"posts": []})
    by_id = {p["id"]: p for p in perf.get("posts", [])}
    toks = _tokens()
    status = {} if not only_due else dict(perf.get("fetch_status") or {})
    hint_checked = False
    changed = False
    items = list(_posted_items())
    media, listed = ig_recent_media(toks["instagram"]) if toks["instagram"] else ([], False)
    alive = {x["id"] for x in media}
    items += list(ig_direct_items(media, {mid for _, mid in items}, t))
    for it, mid in items:
        ch = it["channel"]
        rec = by_id.get(it["id"]) or _base_record(it)
        if rec.get("gone"):
            continue
        if only_due:
            h = _hours_since(rec.get("posted_at") or it.get("posted_at"), t)
            if not due_labels(h, rec.get("checkpoints")):
                continue
        if not toks.get(ch):
            _status_entry(status, ch)
            _note_error(status, ch, [f"{'IG_ACCESS_TOKEN' if ch == 'instagram' else 'THREADS_ACCESS_TOKEN'} がありません"])
            continue
        m, s, errs = _fetch(it, mid, toks)
        if ch == "instagram" and listed and mid not in alive and _is_gone(errs):
            # アカウントの一覧は読めるのに、この投稿だけ無い＝削除された。0件という偽の数字を残さない
            rec.update(_base_record(it), gone=True, metrics={}, score=None,
                       checkpoints={k: v for k, v in (rec.get("checkpoints") or {}).items() if "reach" in v})
            by_id[it["id"]] = rec
            changed = True
            continue
        if errs:
            _status_entry(status, ch)["failed"] += 1
            if ch == "instagram" and any("insights" in e for e in errs) and not hint_checked:
                hint_checked = True
                missing = ig_scope_hint(toks[ch])
                if missing:
                    errs = errs + [f"トークンに権限がありません: {', '.join(missing)}（Meta のシステムユーザーで付け直して再発行）"]
            _note_error(status, ch, errs)
        else:
            _status_entry(status, ch)["ok"] += 1
        rec.update(_base_record(it), metrics=m, score=s, checkpoints=rec.get("checkpoints") or {})
        _stamp_checkpoints(rec, m, t)
        by_id[it["id"]] = rec
        changed = True
    if not changed and only_due:
        return perf
    posts = sorted(by_id.values(), key=lambda p: p.get("posted_at") or "")[-400:]
    out = dict(perf, posts=posts, fetch_status=status)
    if not only_due:
        out["updated_at"] = t.isoformat()
    save_json(PERF, out)
    return out


def _alert_new_failures(perf):
    """前回と違う失敗理由が出たらメールで知らせる（同じ理由を毎日送らない）。"""
    status = perf.get("fetch_status") or {}
    lines = []
    for ch, e in status.items():
        if e.get("reasons"):
            lines.append(f"[{ch}] 取れた {e.get('ok', 0)}件 / 失敗 {e.get('failed', 0)}件")
            lines += [f"  - {r}" for r in e["reasons"]]
    sig = "\n".join(lines)
    last = load_json(DATA / "fetch_alert.json", {}).get("sig")
    if lines and sig != last:
        notify("反応の数字が取れていません", sig + "\n\n数字が取れないと、毎週の改善会議の判定ができません。"
               "理由の多くはトークンの権限不足か期限切れです。")
    save_json(DATA / "fetch_alert.json", {"sig": sig, "at": now().isoformat()})


def capture_due(t=None):
    """30分ごとの予約投稿から呼ぶ。24時間・72時間・7日を過ぎた投稿の値だけを取る。"""
    if DRY_RUN:
        return
    collect(t, only_due=True)


def main(report=True):
    if DRY_RUN:
        print("DRY_RUN: 実績取得はスキップ"); return
    t = now()
    perf = load_json(PERF, {})
    if (perf.get("updated_at") or "")[:10] == t.date().isoformat() and os.environ.get("FORCE") != "1":
        print("今日の反応はもう集めました"); return
    perf = collect(t)
    _alert_new_failures(perf)
    try:  # Googleマップの店舗全体の数字（使えなければ理由を残して先へ進む）
        from . import gbp_perf
        gbp_perf.main()
    except Exception as e:
        print("Googleマップの数字でエラー:", e)
    posts = perf.get("posts", [])
    if posts and report:
        top = sorted(posts, key=lambda p: p.get("score") or 0, reverse=True)[:3]
        notify("先週までの反応レポート", "伸びた投稿 TOP3\n" + "\n".join(
            f"・[{p['channel']}] {p['topic']} … {p['metrics']}" for p in top))


if __name__ == "__main__":
    main()
