# Crea 集客オートパイロット — Claude Code 用ルール

このリポジトリは「Crea athlete & beauty care」（三島駅南口 徒歩3分／鍼灸・整体・美容ケア）の
集客投稿を自動で作り、法規チェックをして、各媒体へ予約投稿する仕組みです。
Claude Code で作業するときは、まずこのファイルを守ってください。

## 1. 仕組みの全体（すでに自動で動いている部分）
| いつ | 何が | どこ |
|---|---|---|
| 毎週日曜 18:17 | 反応を集める → 最新情報を検索 → 来週分を作成 → 法規チェック → 画像作成 → メール | `.github/workflows/weekly-generate.yml` → `crea/insights.py` `crea/generate.py` |
| 30分ごと | 予約時刻を過ぎた投稿を公開 | `publish.yml` → `crea/publish.py` |
| 毎晩 21:40以降の最初の30分起動 | 反応を1日1回集める（取れない理由はメール）・Googleマップの店舗全体の日別の数字 | `publish.yml`（予備：`daily-insights.yml`）→ `crea/insights.py` `crea/gbp_perf.py` |
| 30分ごと（同上） | 投稿から24時間・72時間・7日を過ぎたものだけ、その時点の反応を記録 | `crea/insights.py` の `capture_due` |
| 毎週日曜（生成の直前） | 改善会議：先週の改善を判定 → 数字の根拠つきで改善を最大3つ → メール | `crea/improve.py` → `data/improvements.json` |
| 月2回 | Instagram・Threadsのトークン更新 | `refresh-tokens.yml` |

- 作られた投稿の予約一覧：`data/queue/week-YYYY-MM-DD.json`（`items[]` の `status` が `pending` のものがこれから公開される）
- 反応の記録：`data/performance.json`（投稿ごとの `checkpoints` に 24h・72h・7d の値。比べるのは同じ経過時間どうしだけ）
- Instagramの数字は、予約投稿の分に加えて、手やChromeで出したリール（過去30日）も自動で集める（`kind` が `reel`）。削除された投稿は `gone` とし、0件とは記録しない
- Googleマップの日別の数字：`data/gbp_daily.json`／改善ルールと判定：`data/improvements.json`（法規・config.yaml の事実・投稿の本数は改善ルールで変えられない）
- 投稿画像：`data/images/`

## 1.5 目標と、毎回の改善ループ（院長の指示 2026-12-06）
目標：Creaを「三島で最初に選ばれる鍼灸整体院」にする（※「三島で一番」などの比較表現は投稿に書かない）。
SNS社員（企画係・台本係・画像係・動画係・チェック係）を総動員し、作業のたびに必ず次を1周する。
1. **チェック**：公開待ちの投稿を `crea/compliance.py` と、数字で確定した改善ルール（`knowledge/improvements.md`）で点検する
2. **対策**：伸びないと確定した書き方（1行目の型・長さ・天気の数字・地域名の抜けなど）を、公開前に直す
3. **改善**：直した内容と理由を `knowledge/learnings.md` に残し、翌週の数字で効いたかを判定する

## 1.6 二重投稿の防止と、失敗時の自動修正（院長の指示 2026-12-14：必須）
- **二重投稿の防止は外さない**：投稿する前に「同じ文面が最近の投稿にないか」を必ず確かめる（`crea/dedupe.py`）。
  Instagram・Threads・Googleマップの投稿処理はすべてこれを通す。公開でエラーが返っても実は出ていることがあるので、
  やり直す前に必ず状態を確かめる。`tests/test_dedupe.py` が通らない変更は main に入れない（予約投稿の前にも毎回自動で確認し、通らなければ投稿しない）
- **失敗したら毎回、自動で直す**：Actions が失敗したら ①ログで原因を特定 ②仕組みで直す（その場しのぎにしない）
  ③テストを足して main に反映 ④二重投稿が起きていないか確認 ⑤院長に短く報告。Meta・Google側の一時エラーでも、やり直しの仕組みが足りなければ足す
- トークン切れなど院長の操作が要るもの、課金・削除・設定変更は、直さずに手順を添えて報告する

## 2. 正しい情報の置き場所（ここ以外から事実を作らない）
- 院の住所・時間・電話・メニュー・強み・ターゲット・投稿枠：**`config.yaml`**
- 法規チェックのNG語：**`crea/compliance.py`**（ここが唯一の正。フックもこれを使う）
- 広告ルールの説明と根拠：`knowledge/regulations.md`
- 学び：`knowledge/learnings.md`／最新確認の記録：`knowledge/latest-check-log.md`

## 3. Claude Code での作業の流れ
1. **最新確認**：`/crea-latest-check`（媒体の仕様と広告ルールの変更）
2. **振り返り**：`knowledge/learnings.md` と `data/performance.json` を見て、前回より1つ以上良くする
3. **作る・直す**：
   - 来週分の自動生成を確認・手直し → `/crea-weekly-review`
   - 単発の投稿 → `/crea-gmap-post` `/crea-hpb-blog` `/crea-sns-post` `/crea-line-message`（保存先は `posts/<媒体>/`）
4. **チェック**：`/crea-ad-review`。保存時にはフックが `crea/compliance.py` で自動チェックする
   - Anthropic公式の追加スキル（marketing・small-business・document-skills など）で作った文も、必ず `/crea-ad-review` を通す。使う・使わないの線引きは `knowledge/anthropic-repos.md`
   - 自動生成の指示文の点検 → `/crea-prompt-check`／定期で動くエージェントを作る → `/crea-agent-launch`
5. **学びを残す**：`knowledge/learnings.md` に1〜3行

## 4. 広告ルールの要点（厚労省 あはき・柔整広告ガイドライン 2025-02-18 ほか）
- 効果を約束しない（治る・効く・改善します）。症状名＋効く、と読める書き方をしない
- 技能・経歴の強調、No.1・唯一などの比較、絶対・保証はしない
- 診療・診察・初診・往診・治療・患者・保険取扱い・交通事故取扱いは使わない（治療→施術、患者→お客様、初診→初回）
- お客様の声・ビフォーアフターは使わない。Google口コミのお願いは特典と引き換えにしない
- HPBは「鍼」「灸」「症状」「施術所」なども登録不可ワード（compliance.py の HPB_NG）
- 迷ったら書かない。「お気軽にご相談ください」で締める

## 5. 触るときに確認を取るもの
- `config.yaml`、`crea/`、`.github/workflows/`、`data/queue/`（予約中の投稿は自動公開されるため）
- `python -m crea.generate` の実行（Claude API の料金がかかる）
- `git push`（毎回確認。force push はしない）

## 6. 安全
- APIキー・トークンはファイルに書かない（GitHub Secrets のみ）。フック block_secrets が止める
- このリポジトリは公開（Public）。お客様の個人情報・写真は置かない

## 7. 作業の進め方（Lance Martin「Unhobbling agent harnesses」の9行より／院長の指示 2026-12-12）
1. 終わった作業は、完了基準に照らして確認する。確認済みのものを二重にチェックしない
2. レビューは作業が終わったときに1回だけ。ツールを呼ぶたびにはしない
3. 考えた過程を長々と書き出さない。結果と理由を短く伝える
4. 目標・その理由・完了基準に沿って動く。順番が大事なとき以外は、決まった手順に縛られない
5. シェルなどの汎用ツールを使う。専用のツールに絞るのは、境界を守る必要があるときだけ（例：点検は `crea/compliance.py` と `/crea-ad-review` を必ず通す）
6. サブエージェントは、本当に役立つときだけ使う。必須にしない
7. トークンの上限を見て計画する。作業が終わっていないのに途中で止まらない
8. 経過時間を上限と照らし合わせて、ペースを決める

**例外（9行目「重要・必須でも追加の確認をしない」は採用しない）**
広告ルールの点検、投稿前の点検（Threadsの5点チェックなど）、「5. 触るときに確認を取るもの」、安全の線は、毎回必ず行う。
上の1・2は、これらを減らす理由にしない。
