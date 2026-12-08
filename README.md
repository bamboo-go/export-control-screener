# 懸念事業者スクリーニング PoC

各国の懸念事業者リスト（BIS Entity List / OFAC SDN / EU / METI End User List 等）を取り込み、以下の 2 つを行う PoC です。

- 登録取引先の**定期スクリーニング**（差分検知と通知）
- **取引先調査**（需要者審査に必要な情報の整理、PDFレポート・JSON出力）と、その内容による**リスト照合**

構成は FastAPI、React、PostgreSQL(pg_trgm)、Keycloak(OIDC) で、Docker Compose で起動します。

> ⚠️ 同梱のリストデータ（`backend/fixtures/`）は**すべて架空**のサンプルです。実在のリスト内容ではありません。

設計の詳細（ディレクトリ構成・DB スキーマ・API・照合ロジック）は [docs/DESIGN.md](docs/DESIGN.md) を参照してください。

## 採用した技術と前提

| 項目 | 採用 | 理由 / 前提 |
|---|---|---|
| バックエンド | Python 3.12 / FastAPI / SQLAlchemy 2 | 型ヒントと Pydantic で入出力を検証できる。照合ロジックは純粋関数にしてテストしやすくした |
| スケジューラ | APScheduler（`worker` コンテナ） | 外部のジョブ基盤を使わずに済む。API と別プロセスなので重複起動しない。advisory lock で同時実行も防止 |
| フロント | Vite + React + oidc-client-ts | 軽量な SPA。Authorization Code + PKCE（Client Secret は不要） |
| DB | PostgreSQL 16 + pg_trgm | 候補の絞り込みは DB、最終スコアは Python で計算（DB とテストで同じロジック） |
| IdP | Keycloak 26（`start-dev`） | PoC なので内蔵 H2 を使用。本番は外部 DB と TLS が必要 |
| マイグレーション | 起動時に冪等 DDL | PoC を簡単にするため。本番化時は Alembic に移行する |
| 判定しきい値 | HIGH ≥ 0.85 / MEDIUM ≥ 0.60 | 環境変数で変更できる |
| ロール | `screener_operator` / `screener_admin` の 2 段階 | 参照専用ロールは設けない。参照と照合などの実務は operator、リスト取込などの管理操作は admin |
| 定期実行 | 取込 02:00 / スクリーニング 02:30（JST） | `INGEST_CRON` / `SCREENING_CRON` で変更できる |

## 起動手順

```bash
cp .env.example .env
# .env の change-me-* をすべて変更する（例: openssl rand -hex 16）
docker compose up -d --build
```

| URL | 内容 |
|---|---|
| http://localhost:3000 | Web UI |
| http://localhost:8000/api/docs | API ドキュメント（OpenAPI） |
| http://localhost:8080 | Keycloak（管理者: `KC_ADMIN_USER` / `KC_ADMIN_PASSWORD`） |

- **デモユーザー**は `operator` / `admin` の 2 人です。パスワードは共通で `.env` の `KC_DEMO_USER_PASSWORD` です。
- **初回起動時**、`worker` が次の順に処理します: サンプル取引先 10 社を投入 → 全リストを取込 → 定期スクリーニング。
- **Keycloak の初期設定**は `keycloak/realm-screener.json` を起動時にインポートして作ります（realm / client / ロール / ユーザー）。パスワードと Client Secret は JSON 内の `${...}` プレースホルダに環境変数から展開されるので、ファイルに平文は入りません。
- **realm を作り直す**場合: `docker compose rm -sf keycloak && docker compose up -d keycloak`

### 認証をバイパスして試す（開発専用）

```bash
AUTH_MODE=mock docker compose up -d --build api worker web
```

- 画面右上のセレクタでロールを切り替えられます。
- `APP_ENV=prod` のときは mock モードでは起動しません。

## 動作確認手順

1. **ログインと権限**
   - `operator` でログインし、取引先調査とリスト照合を行います。
   - `screener_*` ロールのないユーザーは何も操作できず、API を直接呼んでも 403 になります。
   - `admin` だけが「リスト取込」を実行できます。
2. **取引先調査**（需要者審査に必要な情報を 1〜7 の順に整理する画面）
   - 1 基本情報 / 2 事業概要 / 3 沿革 / 4 資本・支配関係 / 5 役員 は**公開情報**です。各セクションの「プロンプトをコピー」で生成AI用の依頼文をコピーし、回答を「回答を貼り付けて自動入力」に貼ると入力欄に入ります。AIには最後に JSON（キーは画面の項目名）で答えてもらいます。基本情報で候補が複数返ってきたときは、反映する企業を選べます。JSON が見つからない場合は「項目名: 値」形式として読み取ります（コピー時に改行が消えていても項目名の位置で区切ります）。
   - 6 取引内容 / 7 懸念のチェック は**社内情報**です。AI用のプロンプトには一切入りません。チェック項目は「非該当 / 該当 / 未確認」で答え、未回答と区別します。
   - **人による確認**: 公開情報のセクションには「AIで収集した内容を一次情報で確認しました」のチェックがあり、確認者と日時、確認時点の内容のハッシュ値を記録します。確認後に内容を変えるとチェックは自動で外れます。PDF には確認者・日時、または「未確認」「確認後に変更あり」が載ります。
   - **PDFレポート出力**: サーバー（WeasyPrint）で A4 の PDF を作ります。末尾の「審査結論・承認」は紙面で記入する空欄です。出力のたびに `report_exports` テーブル（追記専用）に出力者・日時・内容の SHA-256 が残ります。調査内容そのものはサーバーに保存しません。
   - **JSONで保存 / 読み込む**: 作業途中や完成版を JSON で保存し、後で読み込んで続きを編集できます。入力内容はブラウザのタブを閉じるまで保持されます（sessionStorage）。
   - 項目の定義（ラベル・AI への指示・公的サイトのリンク）は `backend/app/dossier/definition.py` の 1 か所にあり、画面・プロンプト・PDF に反映されます。
3. **リスト照合**
   - 取引先調査の内容から、取引先本体（正式名称以外は別名として照合）・親会社/株主・役員が照合対象として並びます。1件ずつでも「すべて照合」でも実行でき、結果は取引先調査の「8 リスト照合の結果」と PDF に載ります。入力を変えると「要再照合」になり、古い結果は PDF に載りません。
   - 「名称を直接入力して照合（簡易チェック）」は取引先調査に記録しない単発の照合です。
   - 照合例: 正式名称に `EXAMPLE DYNAMICS LIMITED`（国 CN）→ HIGH、`ｻﾝﾌﾟﾙ精密工業（株）` → HIGH（半角カナと法人格を正規化）、`Orion Trading`（国 AE）→ MEDIUM。
   - 照合はすべて「照合履歴」タブと `adhoc_screening_logs` テーブルに残ります。
4. **定期スクリーニングの差分**: リスト更新で新規ヒットが出るシナリオです。
   ```bash
   # METI リストの更新版を取り込む（Greenleaf Logistics が追加される）
   docker compose exec worker python -m app.cli ingest --source METI --file fixtures/lists/updates/meti_end_user_v2.csv
   docker compose exec worker python -m app.cli screen-periodic
   docker compose logs worker | grep NOTIFY
   ```
   - 取引先 `GreenLeaf Logistics` に `NEW_HIT` と `ESCALATED`（NONE→HIGH）が記録され、通知が 1 件出ます。
   - 変化がない再実行では通知は出ません。
5. **リストの登録・削除履歴**（全ロールが参照可）
   ```bash
   # 元のリストに戻す（Greenleaf が削除される）→ 更新版を再度取り込む（再登録される）
   docker compose exec worker python -m app.cli ingest --source METI
   docker compose exec worker python -m app.cli ingest --source METI --file fixtures/lists/updates/meti_end_user_v2.csv
   ```
   - 「リスト取込」タブの「登録・削除履歴」に、`METI-SAMPLE-003` の「削除」と「再登録」が日時付きで並びます。
   - 取込ジョブの行をクリックするとその取込での変更だけに、リストエントリの「履歴」をクリックするとその事業者の変更だけに絞り込めます。
   - 「削除済みも表示」にチェックを入れると、削除済みのエントリと削除日時も一覧に出ます。
6. **取込エラーの通知**
   ```bash
   docker compose exec worker python -m app.cli ingest --source METI --file fixtures/lists/updates/broken.csv
   ```
   - 取込は `FAILED` になり、`INGESTION_FAILED` が通知されます。
   - 既存のエントリは変更されません。
7. **監査テーブルの保護**
   ```bash
   docker compose exec db psql -U screener -c "DELETE FROM adhoc_screening_logs"   # → ERROR: append-only
   ```
8. **M2M トークン（client_credentials）**
   ```bash
   source .env
   TOKEN=$(curl -s localhost:8080/realms/screener/protocol/openid-connect/token \
     -d grant_type=client_credentials -d client_id=screener-cli -d client_secret=$KC_CLI_CLIENT_SECRET | jq -r .access_token)
   curl -s localhost:8000/api/me -H "Authorization: Bearer $TOKEN"
   ```
9. **テスト**: `docker compose exec api pytest`（71 件。DB 結合テストは専用 DB `screener_test` を作って使う）、フロントエンドは `cd frontend && npm test`（9 件。AI回答（JSON・項目名形式・改行なし）の読み取り・照合対象の組み立て・確認ハッシュがバックエンドと一致すること）

### CLI

```bash
docker compose exec worker python -m app.cli ingest [--source BIS_EL] [--file path]
docker compose exec worker python -m app.cli screen-periodic
docker compose exec worker python -m app.cli screen --name "Example Dynamics" --country CN
docker compose exec worker python -m app.cli seed-counterparties [--force]
```

> 注意: `RUN_ON_STARTUP=true` のままだと、`worker` を再起動するたびに初期フィクスチャを取り込み直します。手順 3 で取り込んだ更新版はその時点で元に戻ります。

## 実フィードの追加方法

1. `ingestion/fetchers/base.py` の `ListFetcher` を継承します。CSV フィードなら `HttpCsvFetcher` と `CsvColumnMap` で列を対応付けるだけで済みます。
2. `ingestion/registry.py` の `build_registry()` にソースコードと Fetcher を登録します。URL は環境変数で渡します。
3. 取込側には次の安全策が組み込み済みです。
   - 0 件や不正な行を含むフィードでは DB を変更しない
   - 同じソースの取込を同時に実行しない
   - 履歴を記録する

---

## Okta への切替ポイント

認証は `AuthProvider` で抽象化してあり、IdP 固有の値はすべて設定値です。**コードの変更は不要**です。

| 設定 | Keycloak（現状） | Okta の例 |
|---|---|---|
| `OIDC_ISSUER` | `http://localhost:8080/realms/screener` | `https://{yourOktaDomain}/oauth2/{authServerId}`（Custom Authorization Server） |
| `OIDC_JWKS_URI` | Keycloak certs | 空にすると Discovery から自動取得（`{issuer}/v1/keys`） |
| `OIDC_AUDIENCE` | `screener-api` | Authorization Server の Audience（例 `api://screener`） |
| `OIDC_ROLES_CLAIM` | `roles` | `groups`（Groups claim を Access Token に追加し、`screener_*` グループを作る） |
| `OIDC_USERNAME_CLAIM` | `preferred_username` | `sub` または `uid` / カスタムクレーム |
| `OIDC_WEB_CLIENT_ID` | `screener-web` | Okta の SPA アプリ（PKCE、Client Secret なし）の Client ID |

- **フロントエンド**: `/config.js` の authority と client_id が環境変数で変わるだけです（`frontend/src/auth.ts`）。
- **バックエンド**: `app/auth/core.py` の `OidcJwtAuthProvider` が署名(JWKS)・`iss`・`aud`・`exp` を検証します。ロールはドット区切りのパスでも指定できます（例: `realm_access.roles`）。
- **Okta 側で必要な作業**:
  - リダイレクト URI と CORS の Trusted Origin に UI の URL を登録する
  - グループ `screener_operator` / `screener_admin` を作る
- **M2M**: `screener-cli` に当たる API Services アプリを作り、client_credentials で発行したトークンにロール（groups 等）が載るように設定します。

## AI 連携の組み込みポイント

- **インターフェース**: `app/ai/advisor.py` の `ScreeningAiAdvisor` です。
  - `summarize_hit(query_info, matched_entry, score) -> str | None`
  - `evaluate_ambiguity(query_info, candidates) -> dict | None`
- **有効化**: `AI_ENABLED=true` にします。
  - `AI_PROVIDER=stub` は外部通信しない定型応答で、配線の確認用です。
  - 既定は `false` で、何も送信せずコストも発生しません。
- **実プロバイダの追加**: `LlmClient.complete(system, payload)` を実装し、`build_ai_advisor()` に分岐を足します。キーは `AI_API_KEY`（SecretStr）から読みます。
- **呼び出し位置**: `ScreeningEngine._apply_ai()` です。
  - リスト照合で MEDIUM 以上の上位 3 件を要約します。
  - 上位候補のスコア差が 0.05 以内なら曖昧さ評価を行います。
  - 定期バッチではコスト抑制のため呼びません。
- **ガード**:
  - **助言のみ**: AI の出力で HIGH/MEDIUM/NONE の判定は変えません。
  - **送信データの最小化**: `build_minimal_payload()` で許可リスト方式にしています。送るのは社名・別名（最大 5 件・各 200 文字）・国と、候補の名称・国・リスト種別・スコアだけです。住所・識別子・社内メモ（`internal_note`）・raw_payload・実行者は**送りません**（テストで検証済み）。
  - **失敗時の扱い**: 例外が起きても本体の処理は続け、ログには例外の型名だけを残します（URL やキーの混入を防ぐため）。

## 本番化時のセキュリティ強化ポイント

1. **TLS とホスト名**
   - すべての通信を HTTPS にする。
   - Keycloak は `start`、外部 DB、`KC_HOSTNAME` を固定して運用する。
   - nginx に HSTS を付ける。
2. **シークレット管理**
   - `.env` をやめ、Vault / AWS Secrets Manager 等から注入する。
   - DB ユーザーを分ける: アプリ用は DML のみ、DDL はマイグレーション用ユーザーだけに許可する。
3. **DB**
   - Alembic でマイグレーションを管理する。
   - アプリ用ロールから監査テーブルへの `UPDATE/DELETE` 権限を `REVOKE` する（トリガと二重化）。
   - バックアップ、PITR、保管期間ポリシーを決める。
4. **認証・認可**
   - トークンの有効期間を短くし、refresh token をローテーションする。
   - `AUTH_MODE=mock` を本番イメージで無効化する（`APP_ENV=prod` では既に起動拒否）。
   - 管理者は MFA を必須にする。
5. **API**
   - レート制限を入れる（リバースプロキシ / WAF）。
   - `APP_ENV=prod` で OpenAPI を非公開にする（実装済み）。
   - CORS は本番オリジンだけに絞る。
   - 長時間の処理（取込・定期スクリーニング）はジョブキューで非同期化する。
6. **監査**
   - 誰がいつ何を見たか（参照ログ）も記録する。
   - ログを SIEM に転送する。
   - 通知の配信失敗を監視・アラートする。
7. **サプライチェーン**
   - 依存ライブラリをロックする（ハッシュ付き）。
   - イメージをスキャンする（Trivy 等）。
   - 非 root・読み取り専用ファイルシステムで動かす（現状は非 root まで）。
8. **データ**
   - 取引先データ（`internal_note` 等）を暗号化して保存する。
   - AI 連携先とデータ処理契約を結び、送信ログを残す。

## 停止

```bash
docker compose down        # データは保持
docker compose down -v     # DB ボリュームも削除
```
