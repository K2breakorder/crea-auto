"""トークン更新が失敗しても、トークンがログ・メール・コマンドの引数に出ないこと（公開リポジトリのため）。"""
import subprocess
import traceback

import pytest

from conftest import Resp
from crea import refresh_tokens as rt

NEW = "DUMMY_NEW_TOKEN_FOR_TEST"


def _setup(monkeypatch, resp, returncode):
    calls, mails = [], []

    def fake_run(args, **kw):
        calls.append((args, kw))
        if returncode and kw.get("check"):
            raise subprocess.CalledProcessError(returncode, args)
        return subprocess.CompletedProcess(args, returncode, "", "HTTP 401: Bad credentials")

    monkeypatch.setattr(rt, "DRY_RUN", False)
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "DUMMY_OLD")
    monkeypatch.setattr(rt.requests, "get", lambda *a, **k: resp)
    monkeypatch.setattr(rt.subprocess, "run", fake_run)
    monkeypatch.setattr(rt, "notify", lambda s, b: mails.append(s + b))
    return calls, mails


def test_save_failure_never_shows_token(monkeypatch, capsys):
    calls, mails = _setup(monkeypatch, Resp(200, {"access_token": NEW}), 1)
    with pytest.raises(SystemExit) as e:
        rt.main()
    assert e.value.code == 1
    out = capsys.readouterr()
    shown = out.out + out.err + "".join(mails) + "".join(traceback.format_exception(e.value))
    assert NEW not in shown
    assert NEW not in " ".join(calls[0][0])
    assert "GH_PAT" in mails[0]


def test_success_passes_token_by_stdin(monkeypatch, capsys):
    calls, mails = _setup(monkeypatch, Resp(200, {"access_token": NEW}), 0)
    rt.main()
    args, kw = calls[0]
    assert NEW not in " ".join(args) and kw["input"] == NEW
    assert NEW not in capsys.readouterr().out and not mails


def test_refresh_failure_is_not_success(monkeypatch):
    calls, mails = _setup(monkeypatch, Resp(400, {"error": "expired"}), 0)
    with pytest.raises(SystemExit):
        rt.main()
    assert not calls and mails
