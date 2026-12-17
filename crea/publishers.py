"""各媒体への投稿処理"""
import os, time, datetime as dt
import requests
from .common import DRY_RUN, image_public_url, notify, now
from . import dedupe

IG_VER = os.environ.get("IG_API_VERSION", "v23.0")
# Metaの統合ログイン（システムユーザートークン）は graph.facebook.com を使う
IG_HOST = os.environ.get("IG_API_HOST") or "graph.facebook.com"
T = 60


class MissingConfig(Exception):
    pass


def _env(name):
    v = os.environ.get(name)
    if not v:
        raise MissingConfig(f"GitHub Secrets に {name} がありません")
    return v


def _check(r):
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:500]}")
    return r.json() if r.text else {}


# ---------------- Instagram（統合ログイン／システムユーザートークン） ----------------
def ig_user_id(tok):
    """IG_USER_ID が未登録なら、トークンの許可情報からInstagramアカウントIDを自動で取り出す"""
    if os.environ.get("IG_USER_ID"):
        return os.environ["IG_USER_ID"]
    d = _check(requests.get(f"https://{IG_HOST}/{IG_VER}/debug_token", timeout=T,
                            params={"input_token": tok, "access_token": tok})).get("data", {})
    for sc in d.get("granular_scopes", []):
        if sc.get("scope") in ("instagram_content_publish", "instagram_basic") and sc.get("target_ids"):
            return sc["target_ids"][0]
    raise MissingConfig("InstagramアカウントIDを特定できません（IG_USER_ID を登録してください）")


def ig_location_id(tok, ig):
    """場所タグ用のID。IG_LOCATION_ID があればそれを使い、なければ
    Instagramとつながっている住所つきFacebookページのIDを自動で探す。見つからなければ None。"""
    v = os.environ.get("IG_LOCATION_ID")
    if not v:
        try:
            from .common import config
            v = str((config().get("clinic") or {}).get("ig_location_id") or "")
        except Exception:
            v = ""
    if v:
        return v
    try:
        r = requests.get(f"https://{IG_HOST}/{IG_VER}/me/accounts", timeout=T, params={
            "fields": "id,name,location,instagram_business_account", "access_token": tok})
        for pg in (r.json().get("data") or []):
            if (pg.get("instagram_business_account") or {}).get("id") == str(ig) and pg.get("location"):
                return pg["id"]
        print("場所タグ用のページが見つかりませんでした:", r.text[:300])
    except Exception as e:
        print("場所タグの確認に失敗:", e)
    return None


OWN_USERNAME = "crea_mishima"  # Crea。ほかのアカウント（ドS塾長・Poland）の鍵では絶対に投稿しない


def ensure_account(url, tok, label):
    """鍵のアカウント名を確かめ、違えば投稿しない。一時エラーで読めないときだけは止めずに続ける"""
    try:
        r = dedupe.with_retry(lambda: requests.get(url, timeout=T, params={"fields": "id,username", "access_token": tok}),
                              tries=2, label=f"{label}アカウント確認")
        name = r.json().get("username") if r.ok else None
    except Exception as e:
        print(f"{label}のアカウント名を確認できませんでした（続けます）:", type(e).__name__)
        return
    if name and name.lower() != OWN_USERNAME:
        raise RuntimeError(f"{label}の鍵のアカウントが違うため投稿しません（今の鍵は @{name}、正しくは @{OWN_USERNAME}）")


def post_instagram(item):
    url = image_public_url(item["image"])
    if DRY_RUN:
        return {"dry_run": True, "image_url": url}
    tok = _env("IG_ACCESS_TOKEN")
    ig = ig_user_id(tok)
    base = f"https://{IG_HOST}/{IG_VER}"
    ensure_account(f"{base}/{ig}", tok, "Instagram")
    dup = dedupe.find_instagram(base, ig, tok, item["text"])
    if dup:  # 前回エラーのまま実は公開されていた → 出し直さない
        print("Instagram：同じ文面がすでに公開済みのため出し直しません", dup)
        return {"media_id": dup, "dedup": True}
    data = {"image_url": url, "caption": item["text"], "access_token": tok}
    loc = ig_location_id(tok, ig)
    if loc:
        data["location_id"] = loc  # 投稿に「Crea athlete & beauty care」の場所タグを付ける
    r = requests.post(f"{base}/{ig}/media", timeout=T, data=data)
    if not r.ok and loc:
        print("場所タグ付きで失敗したため、場所タグなしで再試行:", r.text[:300])
        data.pop("location_id")
        r = requests.post(f"{base}/{ig}/media", timeout=T, data=data)
    c = _check(r)
    cid = c["id"]
    for _ in range(12):  # 画像の取り込み完了を待つ
        s = _check(requests.get(f"{base}/{cid}", timeout=T,
                                params={"fields": "status_code", "access_token": tok}))
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram画像の取り込みに失敗: {s}")
        time.sleep(5)
    p = dedupe.with_retry(lambda: requests.post(f"{base}/{ig}/media_publish", timeout=T,
                                                data={"creation_id": cid, "access_token": tok}), label="Instagram公開")
    if not p.ok:
        time.sleep(20)  # エラーでも実は公開されていることがある
        dup = dedupe.find_instagram(base, ig, tok, item["text"])
        if dup:
            return {"media_id": dup, "dedup": True}
    p = _check(p)
    return {"media_id": p["id"]}


# ---------------- Threads ----------------
def _threads_one(base, uid, tok, text, reply_to=None):
    """作成→30秒待つ→公開。一時エラーはやり直し、エラーでも実は公開済みなら成功として返す"""
    if not reply_to:
        dup = dedupe.find_threads(base, uid, tok, text)
        if dup:  # 前回エラーのまま実は公開されていた → 出し直さない
            print("Threads：同じ文面がすでに公開済みのため出し直しません", dup)
            return dup
    data = {"media_type": "TEXT", "text": text, "access_token": tok}
    if reply_to:
        data["reply_to_id"] = reply_to
    c = _check(dedupe.with_retry(lambda: requests.post(f"{base}/{uid}/threads", timeout=T, data=data),
                                 label="Threads作成"))
    time.sleep(30)  # Metaの推奨：公開前に約30秒待つ
    last = None
    for i in range(4):
        try:
            p = requests.post(f"{base}/{uid}/threads_publish", timeout=T,
                              data={"creation_id": c["id"], "access_token": tok})
        except requests.RequestException as e:
            p, last = None, str(e)
        if p is not None:
            if p.ok:
                return p.json()["id"]
            last = f"{p.status_code}: {p.text[:300]}"
            if p.status_code < 500:
                raise RuntimeError(last)
        time.sleep(20 * (i + 1))
        st = requests.get(f"{base}/{c['id']}", timeout=T,
                          params={"fields": "status", "access_token": tok})
        st = st.json().get("status") if st.ok else None
        print("Threads公開エラーのあとの状態:", st)
        if st == "PUBLISHED":
            return (not reply_to and dedupe.find_threads(base, uid, tok, text)) or f"published:{c['id']}"
        if st in ("ERROR", "EXPIRED"):
            break
    raise RuntimeError(f"Threads公開失敗（やり直し後も）: {last}")


def post_threads(item):
    if DRY_RUN:
        return {"dry_run": True}
    tok = _env("THREADS_ACCESS_TOKEN")
    uid = os.environ.get("THREADS_USER_ID") or "me"  # IDが未登録でも「me」で本人として投稿できる
    base = "https://graph.threads.net/v1.0"
    ensure_account(f"{base}/me", tok, "Threads")
    mid = _threads_one(base, uid, tok, item["text"])
    out = {"media_id": mid}
    if item.get("reply") and not str(mid).startswith("published:"):
        # 2連投稿：2本目を1本目への返信としてつなげる（2026-12-11 院長の指示）
        try:
            out["reply_media_id"] = _threads_one(base, uid, tok, item["reply"], reply_to=mid)
        except Exception as e:  # 1本目は公開済みなので失敗扱いにしない（記録だけ残す）
            out["reply_error"] = str(e)[:300]
    elif item.get("reply"):
        out["reply_error"] = "1本目のIDが確認できず、返信をつなげられませんでした"
    return out


# ---------------- Googleビジネスプロフィール ----------------
def _google_token():
    r = _check(requests.post("https://oauth2.googleapis.com/token", timeout=T, data={
        "client_id": _env("GBP_CLIENT_ID"), "client_secret": _env("GBP_CLIENT_SECRET"),
        "refresh_token": _env("GBP_REFRESH_TOKEN"), "grant_type": "refresh_token"}))
    return r["access_token"]


def post_gbp(item, booking_url):
    body = {"languageCode": "ja", "summary": item["text"][:1500], "topicType": "STANDARD",
            "callToAction": {"actionType": "BOOK", "url": booking_url}}
    if item.get("image"):
        body["media"] = [{"mediaFormat": "PHOTO", "sourceUrl": image_public_url(item["image"])}]
    if DRY_RUN:
        return {"dry_run": True}
    parent = f"accounts/{_env('GBP_ACCOUNT_ID')}/locations/{_env('GBP_LOCATION_ID')}"
    h = {"Authorization": f"Bearer {_google_token()}"}
    dup = dedupe.find_gbp(parent, h, body["summary"])
    if dup:  # 前回エラーのまま実は公開されていた → 出し直さない
        print("Googleマップ：同じ文面がすでに公開済みのため出し直しません", dup)
        return {"post_name": dup, "dedup": True}
    r = _check(requests.post(f"https://mybusiness.googleapis.com/v4/{parent}/localPosts", timeout=T,
                             json=body, headers=h))
    return {"post_name": r.get("name")}


# ---------------- LINE一斉配信（残り通数を確認してから） ----------------
def post_line_broadcast(item):
    if DRY_RUN:
        return {"dry_run": True}
    tok = _env("LINE_CHANNEL_ACCESS_TOKEN")
    h = {"Authorization": f"Bearer {tok}"}
    quota = _check(requests.get("https://api.line.me/v2/bot/message/quota", headers=h, timeout=T))
    used = _check(requests.get("https://api.line.me/v2/bot/message/quota/consumption", headers=h, timeout=T))
    day = (now() - dt.timedelta(days=2)).strftime("%Y%m%d")
    fol = _check(requests.get("https://api.line.me/v2/bot/insight/followers", headers=h, timeout=T,
                              params={"date": day}))
    need = fol.get("targetedReaches") or fol.get("followers") or 0
    left = (quota.get("value") or 0) - (used.get("totalUsage") or 0)
    if quota.get("type") == "limited" and need and left < need:
        raise RuntimeError(f"LINEの残り通数が足りないため配信を見送りました（残り{left}通／必要{need}通）")
    _check(requests.post("https://api.line.me/v2/bot/message/broadcast", headers=h, timeout=T,
                         json={"messages": [{"type": "text", "text": item["text"]}]}))
    return {"sent_to_approx": need, "quota_left_before": left}


# ---------------- ホットペッパー（APIなし → 完成原稿をメールで届ける） ----------------
def post_hpb_blog(item, hpb_admin="https://salonboard.com/login/"):
    notify(f"HPBブログ原稿：{item.get('title','')}",
           "SALON BOARD → 掲載管理 → ブログ に貼り付けて投稿してください（約1分）。\n"
           f"{hpb_admin}\n\n■タイトル\n{item.get('title','')}\n\n■本文\n{item['text']}\n")
    return {"emailed": True}


# ---------------- アメブロ（メール投稿が終了 → 完成原稿をメールで届ける） ----------------
def post_ameblo(item, admin="https://blog.ameba.jp/ucs/entry/srventryinsertinput.do"):
    notify(f"アメブロ原稿：{item.get('title','')}",
           "アメブロの「ブログを書く」に、タイトルと本文を貼り付けて投稿してください（約2分）。\n"
           f"{admin}\n\n■タイトル\n{item.get('title','')}\n\n■本文\n{item['text']}\n")
    return {"emailed": True}
