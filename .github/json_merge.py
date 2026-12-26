"""記録（*.json）を保存するときの git のマージ係（2026-12-26 修理係）。

2つの実行がほぼ同時に記録を書くと、git pull --rebase が posted.json などで衝突し、
保存に失敗して投稿済みの記録が消えるおそれがある（次の回の二重投稿の原因）。
ここでは JSON を中身で3方向マージする：片方だけが変えた所はその変更を採り、
両方が同じキーを足したときは両方の内容を合わせる。id つきの一覧は id ごとに合わせる。
読めない JSON のときは失敗を返し、git の通常の衝突として止める（勝手に消さない）。

使い方（.gitattributes に `*.json merge=jsonunion`）：
  git config merge.jsonunion.driver "python3 .github/json_merge.py %O %A %B"
%A に結果を書く。rebase 中は %A が保存済みの側、%B がこの実行の記録。
"""
import json
import sys

_MISSING = object()


def _by_id(lst):
    if not isinstance(lst, list) or not lst:
        return None
    if not all(isinstance(x, dict) and "id" in x for x in lst):
        return None
    ids = [x["id"] for x in lst]
    if len(set(map(str, ids))) != len(ids):
        return None
    return {str(x["id"]): x for x in lst}


def merge(base, a, b):
    """3方向マージ。a＝保存済みの側、b＝この実行の側。両方が変えた値は b（新しい実行）を採る。"""
    if a == b:
        return a
    if base is not _MISSING and a == base:
        return b
    if base is not _MISSING and b == base:
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        bd = base if isinstance(base, dict) else {}
        out = {}
        for k in list(a.keys()) + [k for k in b.keys() if k not in a]:
            av, bv, ov = a.get(k, _MISSING), b.get(k, _MISSING), bd.get(k, _MISSING)
            if av is _MISSING:
                if ov is not _MISSING and bv == ov:
                    continue  # a が消したもの
                out[k] = bv
            elif bv is _MISSING:
                if ov is not _MISSING and av == ov:
                    continue  # b が消したもの
                out[k] = av
            else:
                out[k] = merge(ov, av, bv)
        return out
    if isinstance(a, list) and isinstance(b, list):
        am, bm = _by_id(a), _by_id(b)
        if am is not None and bm is not None:
            om = _by_id(base) if isinstance(base, list) else None
            om = om or {}
            out = []
            for x in a:
                k = str(x["id"])
                out.append(merge(om.get(k, _MISSING), x, bm[k]) if k in bm else x)
            out += [x for x in b if str(x["id"]) not in am]
            return out
        out = list(a)
        out += [x for x in b if x not in a]
        return out
    return b


def main(argv):
    o_path, a_path, b_path = argv[1:4]
    try:
        with open(a_path, encoding="utf-8") as f:
            raw = f.read()
        a = json.loads(raw)
        lines = raw.splitlines()
        indent = (len(lines[1]) - len(lines[1].lstrip(" "))) if len(lines) > 1 else None
        indent = indent or None
        with open(b_path, encoding="utf-8") as f:
            b = json.load(f)
        try:
            with open(o_path, encoding="utf-8") as f:
                o = json.load(f)
        except (OSError, ValueError):
            o = _MISSING
    except (OSError, ValueError) as e:
        print(f"json_merge: JSON として読めないため自動では合わせません: {e}", file=sys.stderr)
        return 1
    result = merge(o, a, b)
    with open(a_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=indent)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
