# 設計概要

## 1. 構成

```
                ┌──────────── Browser ────────────┐
                │  React SPA (oidc-client-ts, PKCE)│
                └──────┬───────────────┬───────────┘
                 /api  │               │ OIDC login
        ┌──────────────▼───┐     ┌─────▼──────┐
        │ web (nginx)      │     │ keycloak   │  ← Okta へ差替可能
        └──────┬───────────┘     └─────▲──────┘
               │                       │ JWKS（署名検証）
        ┌──────▼───────────┐           │
        │ api (FastAPI)    ├───────────┘
        └──────┬───────────┘
               │            ┌──────────────────┐
        ┌──────▼──────┐     │ worker           │ APScheduler（cron）
        │ PostgreSQL  │◄────┤ 取込 → 定期スクリーニング │
        │ + pg_trgm   │     └──────────────────┘
        └─────────────┘
```

| サービス | 役割 |
|---|---|
| `db` | PostgreSQL 16 + `pg_trgm` |
| `keycloak` | OSS IdP（OIDC）。realm を JSON からインポート |
| `api` | REST API（FastAPI）。JWT 検証・RBAC |
| `worker` | 定期実行（リスト取込 → 定期スクリーニング）。API と分けているので API をスケールしてもジョブは重複しない |
| `web` | SPA の配信と `/api` のリバースプロキシ（nginx, 非 root） |

## 2. ディレクトリ構成

```
backend/
  app/
    config.py              設定（環境変数・SecretStr）
    db.py / models.py      スキーマ・監査保護トリガ
    auth/core.py           AuthProvider（OIDC JWT / Mock）・Principal・ロール階層
    auth/deps.py           FastAPI 依存性（require_role）
    screening/normalize.py 名称正規化
    screening/matcher.py   スコアリング（純粋関数）
    screening/candidates.py 候補検索（pg_trgm / インメモリ）
    screening/engine.py    エンジン（＋AI フック）
    screening/delta.py     差分検知（純粋関数）
    screening/service.py   定期 / 即時スクリーニングのユースケース
    dossier/               取引先調査: 項目定義（definition.py）、検証・正規化（model.py）、PDF（report.py + templates/）
    ingestion/fetchers/base.py Fetcher 基底・CSV/JSON/HTTP 実装
    ingestion/registry.py  ソースと Fetcher の対応表
    ingestion/service.py   取込（履歴・ロック・安全策）
    notify/notifier.py     Notifier（log / webhook / email スタブ / composite）
    ai/advisor.py          ScreeningAiAdvisor・送信データ最小化
    api/routes.py          REST API
    worker.py / cli.py     スケジューラ / CLI
  fixtures/                架空のサンプルリスト・取引先
  tests/                   ユニットテスト
frontend/src/              React SPA（auth.ts, api.ts, pages/*）
keycloak/realm-screener.json
```

## 3. DB スキーマ

| テーブル | 主な列 | 備考 |
|---|---|---|
| `list_entries` | id, list_source, source_entry_id, primary_name, aliases(JSONB), country, address, identifiers(JSONB), raw_payload(JSONB), fetched_at, identifier_values(text[]), content_hash, is_active, first_seen_at, deactivated_at | (list_source, source_entry_id) で一意。ソースから消えたエントリは削除せず `is_active=false` |
| `list_entry_changes` | ingestion_run_id, list_entry_id, list_source, source_entry_id, change_type(ADDED/UPDATED/REMOVED/REACTIVATED), primary_name, changed_fields, before, after, changed_at | 対象事業者ごとの登録・更新・削除履歴。追記専用 |
| `list_entry_names` | entry_id, name_type, original_name, normalized_name, compact_name | `normalized_name` に GIN(gin_trgm_ops) |
| `ingestion_job_runs` | list_source, trigger, triggered_by, started_at, finished_at, status, 件数×4, error_message | 終了後は変更不可・削除不可（トリガ） |
| `counterparties` | id, name, aliases, country, address, identifiers, notify_target, internal_note, last_status, last_score, last_screened_at, is_active, updated_at | 削除は論理削除 |
| `screening_runs` | trigger, started/finished, status, 件数, 実行時しきい値 | 終了後は変更不可 |
| `screening_results` | run_id, counterparty_id, status, top_score, matched_entry_ids, matches | 追記専用 |
| `screening_deltas` | run_id, counterparty_id, delta_type(NEW_HIT/ESCALATED), previous/current status/score, new_entry_ids, detail | 追記専用 |
| `adhoc_screening_logs` | executed_by, query_payload, match_count, top_score, top_status, result_snapshot, executed_at | 追記専用 |
| `notification_logs` | event_type, channel, success, title, error_message | 追記専用（URL 等は保存しない） |

「追記専用」テーブルは `BEFORE UPDATE OR DELETE` トリガで変更を DB レベルで拒否する。
実行履歴テーブルは `RUNNING` の行が 1 回だけ終了状態に更新でき、それ以降の変更と削除は拒否する。

## 4. 照合ロジック

1. **正規化**: NFKC → casefold → 日本語/中国語の法人格を除去（株式会社, (株), 有限公司 …）→ `&`→and、ピリオドは詰める、記号は空白へ → 法人格トークンを除去（inc, ltd, corp, co, llc, gmbh, sa, fze …）。空白なしの `compact` 形も作る。
2. **候補取得**（DB）: `normalized_name % q`（pg_trgm、しきい値 0.2）、compact の一致/部分一致、識別子の配列の重なり。
3. **スコア**（Python。テストと同じ実装）:
   - IDENTIFIER（識別子一致）= 1.0 / EXACT（compact 一致）= 1.0
   - PARTIAL（トークン連続包含 or 部分文字列, 4 文字以上）= 0.70 + 0.25 × 長さ比
   - FUZZY = (trigram 類似度 + 編集類似度) / 2
   - 国の補正: 一致 +0.05 / 不一致 −0.05（識別子一致には適用しない）
4. **判定**: `HIGH ≥ 0.85`、`MEDIUM ≥ 0.60`、それ以外 `NONE`（環境変数で変更可）

## 5. リストの変更履歴

取込のたびに、前回の状態と比べて対象事業者ごとに 1 行ずつ `list_entry_changes` に記録する。

| 種別 | 記録する条件 | before / after |
|---|---|---|
| ADDED（登録） | 初めてソースに現れた | なし / 登録内容 |
| UPDATED（更新） | 名称・別名・国・住所・識別子のどれかが変わった（`changed_fields` に項目名） | 変更前 / 変更後 |
| REMOVED（削除） | ソースから消えた。エントリは消さず `is_active=false`、`deactivated_at` に日時 | 削除前 / なし |
| REACTIVATED（再登録） | 一度消えたエントリが再び現れた | 削除前 / 再登録時 |

- 変化がない取込や、`raw_payload` だけが変わった場合は記録しない。
- 取込ジョブの件数は「新規」に REACTIVATED を含めて数える。
- 取込が失敗した場合はトランザクションごと戻るので、履歴も残らない。

## 6. 差分検知と通知

- `NEW_HIT`: 前回の結果になかったエントリが今回 MEDIUM 以上でマッチした（初回のヒットも含む）
- `ESCALATED`: 判定が悪化した（NONE→MEDIUM/HIGH, MEDIUM→HIGH）
- 改善と「変化なし」は通知しない。通知は 1 回の実行につき 1 件にまとめ、取引先単位で集約する。
- 取込が失敗したときは `INGESTION_FAILED` を通知する。

## 7. API

ロールは `screener_operator`（参照と実務操作）と `screener_admin`（operator の権限に加えて管理操作）の 2 段階。参照専用のロールは設けない。

| Method | Path | 必要ロール |
|---|---|---|
| GET | `/api/health` | なし |
| GET | `/api/me`, `/api/settings` | 認証済み / operator |
| POST | `/api/screening/adhoc` | operator |
| GET | `/api/screening/adhoc-logs` | operator（admin 以外は自分の実行分のみ） |
| POST | `/api/screening/periodic/run` | operator |
| GET | `/api/screening/runs`, `/api/screening/deltas?run_id=` | operator |
| GET/POST/PUT | `/api/counterparties[/{id}]` | operator |
| DELETE | `/api/counterparties/{id}`（論理削除） | admin |
| GET | `/api/counterparties/{id}/results` | operator |
| GET | `/api/lists/sources`, `/api/lists/entries?include_inactive=`, `/api/lists/jobs` | operator |
| GET | `/api/lists/changes?source=&change_type=&run_id=&entry_id=&q=&date_from=&date_to=` | operator |
| POST | `/api/lists/ingest` `{sources?: [...]}` | admin |
| GET | `/api/notifications` | admin |

OpenAPI: http://localhost:8000/api/docs （`APP_ENV=prod` では非公開）

## 8. 画面

取引先調査（需要者審査の情報整理。下記「取引先調査」）/ リスト照合（取引先調査の照合対象または直接入力で照合）/ 定期スクリーニング（差分・実行履歴・今すぐ実行）/ 取引先（一覧・登録・編集・無効化）/ リスト取込（ソース・ジョブ履歴・登録・削除履歴・エントリ）/ 照合履歴。
ロールが足りない操作のボタンは画面に出さない（最終的な判定は API 側で行う）。


## 取引先調査（需要者審査の情報整理）

- **項目定義は 1 か所**: `backend/app/dossier/definition.py`。画面（`GET /api/dossiers/definition`）・生成AIプロンプト・PDF がこの定義から作られる。セクションは `source: "ai"`（公開情報。AI 用プロンプトを出す）と `"internal"`（社内情報。プロンプトに一切入れない）に分かれる。
- **内容はサーバーに保存しない**: 作業中はブラウザの sessionStorage、保存は利用者の手元の JSON。読み込み時は `POST /api/dossiers/normalize` で検証し、定義にない項目・不正な値を落とす（`schema_version` が新しすぎるものは拒否）。
- **PDF はサーバー生成**: `POST /api/dossiers/report.pdf` で Jinja2 → WeasyPrint（Noto Sans CJK）。正規化した内容の正準 JSON の SHA-256 を PDF に印字し、`report_exports`（追記専用。出力者・日時・ハッシュ・未確認セクション・照合件数）に記録する。手元の JSON/PDF がどの出力に当たるかを後から照合できる。
- **人による確認**: AI セクションごとに `verification {by, at, hash}` を持つ。hash は確認時点の値の正準 JSON（キー順・区切り文字なし）の SHA-256 で、フロント（`frontend/src/dossier/hash.ts`）とバックエンド（`model.section_hash`）で同じテストベクタを使って一致を保証する。値が変わると PDF 上は「確認後に変更あり」になる（画面では編集時に確認を自動解除）。
- **照合結果**: リスト照合タブの結果（判定・上位候補・照合履歴ID・照合に使ったリストの取込日時）を `screening` としてドキュメントに持つ。入力が変わった対象の結果は「要再照合」とし、PDF には載せない。
- **審査結論・承認**は判断をシステムに持たせないため、PDF 上の記入欄のみ。
