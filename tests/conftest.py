"""テストは本物のAPI・メール・リポジトリのデータに触れない。
data/ と knowledge/learnings.md は一時フォルダに差し替える。"""
import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from crea import common, insights, improve, gbp_perf

ROOT = Path(__file__).resolve().parent.parent
JST = common.JST


class Resp:
    def __init__(self, status=200, data=None, text=None):
        self.status_code = status
        self._data = data if data is not None else {}
        self.text = text if text is not None else json.dumps(self._data)
        self.ok = status < 400

    def json(self):
        return self._data


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "queue").mkdir(parents=True)
    learn = tmp_path / "learnings.md"
    learn.write_text("# 学び\n", encoding="utf-8")
    monkeypatch.setattr(common, "QUEUE", data / "queue")
    for mod in (insights, improve, gbp_perf):
        monkeypatch.setattr(mod, "DATA", data)
    monkeypatch.setattr(insights, "PERF", data / "performance.json")
    monkeypatch.setattr(improve, "IMPROVEMENTS", data / "improvements.json")
    monkeypatch.setattr(improve, "LEARNINGS", learn)
    monkeypatch.setattr(gbp_perf, "OUT", data / "gbp_daily.json")
    mails = []
    for mod in (insights, improve, gbp_perf):
        monkeypatch.setattr(mod, "notify", lambda s, b, _m=mails: _m.append((s, b)))
    monkeypatch.setattr(insights, "DRY_RUN", False)
    monkeypatch.setattr(gbp_perf, "DRY_RUN", False)
    monkeypatch.setattr(improve, "DRY_RUN", False)
    for k in ("IG_ACCESS_TOKEN", "THREADS_ACCESS_TOKEN", "FORCE", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    class Box:
        pass
    b = Box()
    b.data, b.learn, b.mails = data, learn, mails

    def put_queue(name, items):
        (data / "queue" / name).write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    b.put_queue = put_queue
    b.read = lambda name: json.loads((data / name).read_text(encoding="utf-8"))
    return b


def at(s):
    return dt.datetime.fromisoformat(s)
