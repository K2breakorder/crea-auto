"""InstagramのGoogleマップ転載（mirror_to_gbp）を、どの日にするかを決める。

2026-12-06〜：channels.gbp.one_per_day が false（いまの設定）なら、毎回転載する（専用投稿・MEO夜間の日も）。
one_per_day が true の時だけ、Googleマップが1日2本以上にならないよう、次の日は転載しない:
- その日に Googleマップ（gbp）の予約がある
- config.yaml の gbp の投稿枠の曜日（火・木 10:00、土 9:00 など）
- channels.instagram.no_mirror_weekdays の曜日（crea-meo-night のGoogleマップ投稿日：金・日）
転載しない Instagram 項目には gbp_mirror = {"status": "skip", "reason": ...} の印を付ける。
publish.py は gbp_mirror がある項目を転載しない。crea-meo-night はこの印を見て「転載なし」と判定する。
"""
import datetime as dt
from .common import all_queue_items

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
INACTIVE = ("skip", "expired", "failed", "held")


def skip_reason(day: dt.date, cfg: dict, extra_items=()):
    """その日の Instagram を転載しない理由。転載してよい日は None。"""
    if not cfg["channels"].get("instagram", {}).get("mirror_to_gbp", True):
        return "転載の設定がオフ"
    if not cfg["channels"].get("gbp", {}).get("one_per_day", True):
        return None   # 毎回Instagramと同じ内容をGoogleマップにも出す
    iso = day.isoformat()
    for _, q in all_queue_items():
        for it in list(q.get("items", [])):
            if it.get("channel") == "gbp" and str(it.get("scheduled_at", ""))[:10] == iso \
                    and it.get("status") not in INACTIVE:
                return f"同じ日にGoogleマップ投稿（{it.get('id')}）があるため"
    for it in extra_items:
        if it.get("channel") == "gbp" and str(it.get("scheduled_at", ""))[:10] == iso:
            return f"同じ日にGoogleマップ投稿（{it.get('id')}）があるため"
    wd = DAYS[day.weekday()]
    g = cfg["channels"].get("gbp", {})
    if g.get("enabled") and wd in {s["day"] for s in g.get("slots", [])}:
        return f"Googleマップの投稿枠がある曜日（{wd}）のため"
    if wd in (cfg["channels"]["instagram"].get("no_mirror_weekdays") or []):
        return f"crea-meo-night のGoogleマップ投稿日（{wd}）のため"
    return None


def mark(item: dict, cfg: dict, extra_items=()) -> bool:
    """転載しない日の Instagram 項目に印を付ける。付けたら True。本文・時刻は変えない。"""
    if item.get("channel") != "instagram" or item.get("gbp_mirror"):
        return False
    day = dt.date.fromisoformat(str(item["scheduled_at"])[:10])
    reason = skip_reason(day, cfg, extra_items)
    if reason:
        item["gbp_mirror"] = {"status": "skip", "reason": reason}
        return True
    return False
