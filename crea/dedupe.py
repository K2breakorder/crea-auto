"""二重投稿の防止（院長の指示 2026-12-14：全媒体で必須）

投稿の前に「同じ文面が最近の投稿にもうないか」を確かめ、あれば出し直さない。
公開でエラーが返っても実は出ていることがあるため（Metaでよく起きる）、
失敗した投稿を次の起動でやり直すときも、この確認で二重投稿を防ぐ。
確認そのものが失敗したときは、投稿を止めない（None を返す）。
"""
import re, time
import requests

T = 60


def norm(s):
    """空白・改行・ハッシュタグの並びの違いは同じとみなす"""
    return re.sub(r"\s+", "", s or "")


def same(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    return a == b or (len(a) > 40 and (a[:120] == b[:120]))


def with_retry(fn, tries=3, label=""):
    """500番台・通信エラーだけ、間をあけてやり直す。400番台はすぐ返す"""
    last = None
    for i in range(tries):
        try:
            r = fn()
        except requests.RequestException as e:
            last = e
        else:
            if r.status_code < 500:
                return r
            last = r
        if i < tries - 1:
            print(f"{label} 一時エラー → {15 * (i + 1)}秒後にやり直し")
            time.sleep(15 * (i + 1))
    if isinstance(last, Exception):
        raise last
    return last


def find_threads(base, uid, tok, text, limit=15):
    try:
        r = requests.get(f"{base}/{uid}/threads", timeout=T,
                         params={"fields": "id,text", "limit": limit, "access_token": tok})
        for t in (r.json().get("data") or []) if r.ok else []:
            if same(t.get("text"), text):
                return t["id"]
    except Exception as e:
        print("Threadsの最近の投稿を確認できませんでした（続けます）:", e)
    return None


def find_instagram(base, ig, tok, caption, limit=15):
    try:
        r = requests.get(f"{base}/{ig}/media", timeout=T,
                         params={"fields": "id,caption", "limit": limit, "access_token": tok})
        for m in (r.json().get("data") or []) if r.ok else []:
            if same(m.get("caption"), caption):
                return m["id"]
    except Exception as e:
        print("Instagramの最近の投稿を確認できませんでした（続けます）:", e)
    return None


def find_gbp(parent, headers, summary, limit=10):
    try:
        r = requests.get(f"https://mybusiness.googleapis.com/v4/{parent}/localPosts", timeout=T,
                         params={"pageSize": limit}, headers=headers)
        for p in (r.json().get("localPosts") or []) if r.ok else []:
            if same(p.get("summary"), summary):
                return p.get("name")
    except Exception as e:
        print("Googleマップの最近の投稿を確認できませんでした（続けます）:", e)
    return None
