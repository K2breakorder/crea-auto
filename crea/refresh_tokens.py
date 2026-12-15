"""Instagram・Threadsの長期トークン（60日で失効）を自動更新し、GitHub Secretsを書き換える
（月2回実行）"""
import os, subprocess, requests
from .common import notify, DRY_RUN

TARGETS = [
    # Instagramは統合ログインのシステムユーザートークン（無期限）なので更新不要
    ("THREADS_ACCESS_TOKEN", "https://graph.threads.net/refresh_access_token", "th_refresh_token"),
]


def main():
    errors = []
    for secret, url, grant in TARGETS:
        tok = os.environ.get(secret)
        if not tok:
            continue
        if DRY_RUN:
            print("DRY_RUN:", secret); continue
        r = requests.get(url, params={"grant_type": grant, "access_token": tok}, timeout=30)
        if not r.ok or "access_token" not in r.json():
            errors.append(f"{secret}: {r.text[:300]}"); continue
        # トークンは標準入力で渡す。引数（--body）で渡すと、失敗したときのエラー文に出て、
        # 公開リポジトリのログから誰でも読めてしまう（2026-12-16 に発覚）。
        res = subprocess.run(["gh", "secret", "set", secret], input=r.json()["access_token"],
                             text=True, capture_output=True)
        if res.returncode != 0:
            errors.append(f"{secret}: 新しいトークンをGitHubに保存できませんでした"
                          "（GH_PAT が無効・期限切れか、権限不足の可能性）。"
                          "GH_PAT を作り直してSecretsに登録してください。今のトークンは期限まで使えます。")
            continue
        print("更新:", secret)
    if errors:
        notify("トークン更新に失敗しました", "\n".join(errors) +
               "\n\n手順書の『トークンの取り直し』で再発行してください。")
        raise SystemExit(1)  # 失敗を「成功」に見せない


if __name__ == "__main__":
    main()
