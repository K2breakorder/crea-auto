"""同時に動いた2つの実行の記録が、保存のときに衝突して消えないこと（2026-12-26 修理係）。
きっかけ：godhand-threads run 51874598609。待たされた実行が古い posted.json から始まり、
保存の git pull --rebase が posted.json で5回とも衝突して失敗した。"""
import json, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / ".github"))
import json_merge  # noqa: E402


def test_both_new_keys_kept():
    base = {"x": {"media_id": "1"}}
    a = {**base, "y": {"media_id": "2", "posted_at": "t1"}}
    b = {**base, "y": {"media_id": "2", "posted_at": "t2"}, "z": {"media_id": "3"}}
    m = json_merge.merge(base, a, b)
    assert set(m) == {"x", "y", "z"} and m["y"]["media_id"] == "2"


def test_one_side_change_wins():
    base = {"items": [{"id": "p1", "status": "pending"}, {"id": "p2", "status": "pending"}]}
    a = {"items": [{"id": "p1", "status": "posted"}, {"id": "p2", "status": "pending"}]}
    b = {"items": [{"id": "p1", "status": "pending"}, {"id": "p2", "status": "posted"}]}
    m = json_merge.merge(base, a, b)
    assert [i["status"] for i in m["items"]] == ["posted", "posted"]
    assert len(m["items"]) == 2  # id つきの一覧は重複させない（二重投稿の原因になるため）


def test_git_rebase_resolves(tmp_path):
    g = lambda *a: subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True, text=True)
    g("init", "-q", "-b", "main"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "json_merge.py").write_text((ROOT / ".github" / "json_merge.py").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / ".gitattributes").write_text((ROOT / ".gitattributes").read_text(encoding="utf-8"), encoding="utf-8")
    f = tmp_path / "posted.json"
    f.write_text(json.dumps({"a": 1}, indent=1)); g("add", "."); g("commit", "-qm", "base")
    g("checkout", "-qb", "other"); f.write_text(json.dumps({"a": 1, "b": {"id": "9", "t": "x"}}, indent=1)); g("commit", "-qam", "o")
    g("checkout", "-q", "main"); f.write_text(json.dumps({"a": 1, "b": {"id": "9", "t": "y"}, "c": 3}, indent=1)); g("commit", "-qam", "m")
    g("config", "merge.jsonunion.driver", f"{sys.executable} .github/json_merge.py %O %A %B")
    g("rebase", "other")
    d = json.loads(f.read_text())
    assert d["a"] == 1 and d["b"]["id"] == "9" and d["c"] == 3


def test_workflows_use_latest_main_and_merge_driver():
    assert "merge=jsonunion" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    for f in sorted(WF.glob("*.yml")):
        if f.name == "bootstrap.yml":
            continue
        t = f.read_text(encoding="utf-8")
        if not re.search(r"^[^#\n]*\bgit push\b", t, re.M):
            continue
        assert "merge.jsonunion.driver" in t, f.name
        # 待たされた実行が、起動時点の古い記録から始めないこと
        for m in re.finditer(r"uses: actions/checkout@v4\n(.*)", t):
            assert "github.ref_name" in m.group(1), f.name
