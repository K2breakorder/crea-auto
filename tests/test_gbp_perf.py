"""Googleマップの店舗全体の数字（Business Profile Performance API）"""
from crea import gbp_perf, publishers
from tests.conftest import Resp, at

BODY = {"multiDailyMetricTimeSeries": [{"dailyMetricTimeSeries": [
    {"dailyMetric": "BUSINESS_IMPRESSIONS_MOBILE_MAPS", "timeSeries": {"datedValues": [
        {"date": {"year": 2026, "month": 11, "day": d}, "value": str(10 + d)} for d in range(24, 31)]}},
    {"dailyMetric": "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH", "timeSeries": {"datedValues": [
        {"date": {"year": 2026, "month": 11, "day": 27}, "value": "5"},
        {"date": {"year": 2026, "month": 11, "day": 28}}]}},          # 0の日は value が無い
    {"dailyMetric": "CALL_CLICKS", "timeSeries": {"datedValues": [
        {"date": {"year": 2026, "month": 11, "day": 27}, "value": "2"}]}},
]}]}


class FakeGoogle:
    def __init__(self, status=200, body=None, text=None):
        self.status, self.body, self.text, self.calls = status, body or {}, text, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        return Resp(self.status, self.body, self.text)


def _keys(monkeypatch):
    monkeypatch.setattr(publishers, "_google_token", lambda: "TOK")
    monkeypatch.setenv("GBP_LOCATION_ID", "123")
    monkeypatch.setattr(gbp_perf, "now", lambda: at("2026-12-04T21:43:00+09:00"))


def test_parse_sums_maps_and_search():
    days = gbp_perf.parse(BODY)
    assert days["2026-11-27"] == {"maps": 37, "search": 5, "calls": 2, "directions": 0, "website": 0, "impressions": 42}
    assert days["2026-11-28"]["search"] == 0


def test_daily_numbers_and_post_window(sandbox, monkeypatch):
    _keys(monkeypatch)
    sandbox.put_queue("meo-night.json", [{"id": "gbp-meo-1127-1000", "channel": "gbp", "status": "posted",
                                          "topic": "駐車場", "posted_at": "2026-11-27T10:00:30+09:00"}])
    fake = FakeGoogle(200, BODY)
    data = gbp_perf.main(session=fake)
    url, params, headers = fake.calls[0]
    assert url.endswith("/locations/123:fetchMultiDailyMetricsTimeSeries") and headers["Authorization"] == "Bearer TOK"
    assert ("dailyMetrics", "CALL_CLICKS") in params and ("dailyRange.endDate.day", 3) in params
    w = data["post_windows"]["gbp-meo-1127-1000"]
    assert w["kind"] == "meo-night" and w["complete"] and w["before_avg"] == 35.0
    assert [d["offset"] for d in w["days"]] == [-3, -2, -1, 0, 1, 2, 3]
    assert data["status"]["ok"] and sandbox.mails == []


def test_service_disabled_explains_setting_and_does_not_raise(sandbox, monkeypatch):
    _keys(monkeypatch)
    fake = FakeGoogle(403, {"error": {"status": "PERMISSION_DENIED"}},
                      text='{"error": {"details": [{"reason": "SERVICE_DISABLED"}]}}')
    data = gbp_perf.main(session=fake)
    assert data["status"]["ok"] is False and "Business Profile Performance API" in data["status"]["reason"]
    gbp_perf.main(session=fake)                      # 同じ理由はもう送らない
    assert len(sandbox.mails) == 1 and "有効" in sandbox.mails[0][1]


def test_missing_keys_are_reported(sandbox, monkeypatch):
    monkeypatch.setattr(gbp_perf, "now", lambda: at("2026-12-04T21:43:00+09:00"))
    for k in ("GBP_CLIENT_ID", "GBP_CLIENT_SECRET", "GBP_REFRESH_TOKEN", "GBP_LOCATION_ID"):
        monkeypatch.delenv(k, raising=False)
    data = gbp_perf.main(session=FakeGoogle())
    assert "未登録" in data["status"]["reason"]


def test_explain_messages():
    assert "business.manage" in gbp_perf.explain(403, "ACCESS_TOKEN_SCOPE_INSUFFICIENT")
    assert "利用申請" in gbp_perf.explain(429, "Quota exceeded")
    assert "GBP_LOCATION_ID" in gbp_perf.explain(404, "")
