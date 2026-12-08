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
| `list_entries` | id, list_source, source_entry_id, primary_name, aliases(JSONB), country, address, identifiers(JSONB), raw_payload(JSONB), fetched_at, identifier_values(text[]), content_hash, is_active | (list_source, source_entry_id) で一意。ソースから消えたエントリは削除せず `is_active=false` |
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

## 5. 差分検知と通知

- `NEW_HIT`: 前回の結果になかったエントリが今回 MEDIUM 以上でマッチした（初回のヒットも含む）
- `ESCALATED`: 判定が悪化した（NONE→MEDIUM/HIGH, MEDIUM→HIGH）
- 改善と「変化なし」は通知しない。通知は 1 回の実行につき 1 件にまとめ、取引先単位で集約する。
- 取込が失敗したときは `INGESTION_FAILED` を通知する。

## 6. API

| Method | Path | 必要ロール |
|---|---|---|
| GET | `/api/health` | なし |
| GET | `/api/me`, `/api/settings` | 認証済み / viewer |
| POST | `/api/screening/adhoc` | operator |
| GET | `/api/screening/adhoc-logs` | viewer（admin 以外は自分の実行分のみ） |
| POST | `/api/screening/periodic/run` | operator |
| GET | `/api/screening/runs`, `/api/screening/deltas?run_id=` | viewer |
| GET/POST/PUT | `/api/counterparties[/{id}]` | viewer / operator |
| DELETE | `/api/counterparties/{id}`（論理削除） | admin |
| GET | `/api/counterparties/{id}/results` | viewer |
| GET | `/api/lists/sources`, `/api/lists/entries`, `/api/lists/jobs` | viewer |
| POST | `/api/lists/ingest` `{sources?: [...]}` | admin |
| GET | `/api/notifications` | admin |

OpenAPI: http://localhost:8000/api/docs （`APP_ENV=prod` では非公開）

## 7. 画面

即時スクリーニング / 定期スクリーニング（差分・実行履歴・今すぐ実行）/ 取引先（一覧・登録・編集・無効化）/ リスト取込（ソース・ジョブ履歴・エントリ）/ 照合履歴。
ロールが足りない操作のボタンは画面に出さない（最終的な判定は API 側で行う）。
