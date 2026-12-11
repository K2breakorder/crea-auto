# ECC（Everything Claude Code）から取り込んだもの

- 出どころ：本家 https://github.com/affaan-m/ECC（コミット 4adeee6、MITライセンス。`.claude/rules/ecc/LICENSE-ECC`）
- 注意：名前に Claude Code とありますが、Anthropic公式ではなく個人開発のオープンソースです
- 取り込み日：2026-12-12（院長の依頼「公式のECCを設定して」。範囲は「必要な分だけ」）

## 優先順位
1. このリポジトリの `CLAUDE.md`・`config.yaml`・`crea/compliance.py` が最優先。ECCの書き方と食い違ったら、こちらに従う
2. ECCのスキルで作った文章（content-engine・seo・brand-voice など）も、必ず `/crea-ad-review` を通す
3. ECCのルールにある「80%テスト必須」「全エンドポイントにレート制限」などのWebアプリ向けの項目は、この仕組みに当てはまる所だけ使う

## 入れたもの（.claude/ 配下）
| 種類 | 名前 | 使いどころ |
|---|---|---|
| スキル | python-patterns・python-testing | `crea/` のPythonを直すとき |
| スキル | security-review・security-scan | 鍵の書き込み・公開リポジトリの点検（security-scan は npx の AgentShield を使う） |
| スキル | verification-loop | 直した後の確認手順 |
| スキル | search-first | 作る前に既存の仕組み・道具を探す |
| スキル | seo・content-engine・brand-voice | 投稿・ブログの構成と口調（最後は /crea-ad-review） |
| スキル | prompt-optimizer・cost-aware-llm-pipeline | 生成の指示文の改善、Claude APIの料金を抑える（/crea-prompt-check と併用） |
| スキル | automation-audit-ops | 自動化（GitHub Actions・cron-job.org）の点検 |
| エージェント | python-reviewer・code-reviewer・security-reviewer・silent-failure-hunter・seo-specialist | コードの点検、黙って失敗している所の発見、SEO |
| ルール | `.claude/rules/ecc/`（common: security・code-review・coding-style／python: coding-style・security・testing・patterns） | コードを書くときの約束 |

## 入れなかったもの
- ECCのフック（Node製）：既存の block_secrets・ad_check と重なるため
- 他言語・Webフレームワーク用、金融・医療システム用など、Creaに関係のない約300のスキル
- 更新するときは本家の新しいコミットから同じ名前のフォルダだけ差し替える
