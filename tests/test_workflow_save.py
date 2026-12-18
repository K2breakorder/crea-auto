"""記録の保存（git push）が一時的な通信エラーで失敗しないこと（2026-12-19 修理係）。
保存に失敗すると投稿済みの記録が消え、次の回の二重投稿の原因になるため、やり直しの仕組みを必須にする。"""
import pathlib, re, yaml

WF = pathlib.Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _push_lines():
    for f in sorted(WF.glob("*.yml")):
        if f.name == "bootstrap.yml":
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if re.search(r"\bgit push\b", line) and not line.strip().startswith("#"):
                yield f.name, line


def test_workflows_parse():
    for f in WF.glob("*.yml"):
        yaml.safe_load(f.read_text(encoding="utf-8"))


def test_every_push_retries():
    lines = list(_push_lines())
    assert lines, "保存の行が見つからない"
    for name, line in lines:
        assert "for i in 1 2 3 4 5" in line and "sleep" in line and "git pull --rebase" in line, name
        assert "--force" not in line and " -f" not in line, name
