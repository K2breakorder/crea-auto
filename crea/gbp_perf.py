"""Googleマップ（ビジネスプロフィール）の店舗全体の数字を毎日記録する。
Business Profile Performance API の fetchMultiDailyMetricsTimeSeries を、投稿と同じ鍵（business.manage）で読む。
- data/gbp_daily.json の days に日別の 表示回数・電話・経路・サイトのクリック を残す
- 投稿日（crea-auto のGoogleマップ投稿・Instagramからの転載・meo-night）の前後3日を並べて post_windows に残す
- 使えないときは理由と必要な設定をメールで知らせ、ほかの処理は止めない
"""
import datetime as dt
import requests
from .common import DATA, DRY_RUN, all_queue_items, load_json, save_json, notify, now

URL = "https://businessprofileperformance.googleapis.com/v1/locations/{loc}:fetchMultiDailyMetricsTimeSeries"
METRICS = {
    "BUSINESS_IMPRESSIONS_DESKTOP_MAPS": "maps", "BUSINESS_IMPRESSIONS_MOBILE_MAPS": "maps",
    "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH": "search", "BUSINESS_IMPRESSIONS_MOBILE_SEARCH": "search",
    "CALL_CLICKS": "calls", "BUSINESS_DIRECTION_REQUESTS": "directions", "WEBSITE_CLICKS": "website",
}
OUT = DATA / "gbp_daily.json"
WINDOW = 3          # 投稿日の前後に並べる日数
LOOKBACK = 21       # 毎日、直近3週間を取り直す（Googleの数字は数日遅れて確定する）


def explain(status, text):
    """エラーから、理由と必要な設定を日本語で返す。"""
    t = text or ""
    if status == 403 and ("SERVICE_DISABLED" in t or "has not been used" in t or "is disabled" in t):
        return ("Google Cloud のプロジェクトで「Business Profile Performance API」が有効になっていません。"
                "Google Cloud コンソール →「APIとサービス」→「ライブラリ」で Business Profile Performance API を有効にしてください。")
    if status == 403 and ("SCOPE" in t.upper() or "insufficient" in t.lower()):
        return ("鍵（GBP_REFRESH_TOKEN）に https://www.googleapis.com/auth/business.manage の許可がありません。"
                "このスコープで取り直して GitHub Secrets を更新してください。")
    if status == 429 or "quota" in t.lower():
        return ("APIの割り当てが0か上限です。Business Profile API の利用申請（アクセスリクエスト）が通っているか確認してください。")
    if status == 401:
        return "Googleへのログインに失敗しました（GBP_CLIENT_ID / SECRET / REFRESH_TOKEN を確認）。"
    if status == 403:
        return "この店舗の数字を見る権限がありません（ビジネスプロフィールのオーナーまたは管理者のGoogleアカウントで鍵を作り直してください）。"
    if status == 404:
        return "店舗が見つかりません（GBP_LOCATION_ID を確認）。"
    return f"取得できませんでした（HTTP {status}）"


def _range_params(start, end):
    p = [("dailyMetrics", m) for m in METRICS]
    for key, d in (("startDate", start), ("endDate", end)):
        p += [(f"dailyRange.{key}.year", d.year), (f"dailyRange.{key}.month", d.month), (f"dailyRange.{key}.day", d.day)]
    return p


def parse(body):
    days = {}
    for multi in body.get("multiDailyMetricTimeSeries", []):
        for s in multi.get("dailyMetricTimeSeries", []):
            key = METRICS.get(s.get("dailyMetric"))
            if not key:
                continue
            for dv in (s.get("timeSeries") or {}).get("datedValues", []):
                d = dv.get("date") or {}
                if not d.get("year"):
                    continue
                iso = f"{d['year']:04d}-{d['month']:02d}-{d['day']:02d}"
                day = days.setdefault(iso, {"maps": 0, "search": 0, "calls": 0, "directions": 0, "website": 0})
                day[key] += int(dv.get("value") or 0)   # 0の日は value が省かれる
    for day in days.values():
        day["impressions"] = day["maps"] + day["search"]
    return days


def post_dates():
    """Googleマップに出た投稿の (id, 日付, 種類)。"""
    out = []
    for f, q in all_queue_items():
        for it in q.get("items", []):
            if it.get("channel") == "gbp" and it.get("status") == "posted" and it.get("posted_at"):
                kind = "meo-night" if f.name == "meo-night.json" else "gbp"
                out.append((it["id"], it["posted_at"][:10], kind, it.get("topic")))
            mir = it.get("gbp_mirror") or {}
            if it.get("channel") == "instagram" and mir.get("status") == "posted":
                out.append((it["id"] + "-gbp", (mir.get("posted_at") or it.get("posted_at") or "")[:10],
                            "instagram転載", it.get("topic")))
    return [x for x in out if x[1]]


def windows(days, posts):
    res = {}
    for pid, date, kind, topic in posts:
        d0 = dt.date.fromisoformat(date)
        rows = []
        for k in range(-WINDOW, WINDOW + 1):
            iso = (d0 + dt.timedelta(days=k)).isoformat()
            rows.append(dict(days.get(iso) or {}, date=iso, offset=k))
        before = [r["impressions"] for r in rows if r["offset"] < 0 and "impressions" in r]
        after = [r["impressions"] for r in rows if r["offset"] >= 0 and "impressions" in r]
        res[pid] = {"date": date, "kind": kind, "topic": topic, "days": rows,
                    "before_avg": round(sum(before) / len(before), 1) if before else None,
                    "after_avg": round(sum(after) / len(after), 1) if after else None,
                    "complete": len(before) == WINDOW and len(after) == WINDOW + 1}
    return res


def main(session=requests):
    if DRY_RUN:
        print("DRY_RUN: Googleマップの数字はスキップ"); return None
    from . import publishers as P
    data = load_json(OUT, {"days": {}, "post_windows": {}})
    today = now().date()
    try:
        tok = P._google_token()
        loc = P._env("GBP_LOCATION_ID")
        r = session.get(URL.format(loc=loc), params=_range_params(today - dt.timedelta(days=LOOKBACK),
                                                                   today - dt.timedelta(days=1)),
                        headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        if r.status_code >= 400:
            raise RuntimeError(explain(r.status_code, r.text))
        data["days"].update(parse(r.json()))
        data["status"] = {"ok": True, "at": now().isoformat(), "reason": None}
    except Exception as e:
        reason = str(e) if not isinstance(e, P.MissingConfig) else f"{e}（Googleマップの鍵が未登録）"
        prev = (data.get("status") or {}).get("reason")
        data["status"] = {"ok": False, "at": now().isoformat(), "reason": reason}
        if reason != prev:
            notify("Googleマップの数字が取れません",
                   reason + "\n\nほかの処理（投稿・反応集め）はそのまま動いています。設定できたら翌日から記録されます。")
    data["post_windows"] = windows(data["days"], post_dates())
    data["updated_at"] = now().isoformat()
    save_json(OUT, data)
    return data


if __name__ == "__main__":
    main()
