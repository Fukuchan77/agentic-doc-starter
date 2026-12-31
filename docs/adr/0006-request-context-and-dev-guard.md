# ADR-0006: RequestContext と開発用認証ガード

## 判断

`services/api` の業務エンドポイントは `RequestContext` ポート経由でテナント ID・利用者 ID・ロールを受け取る。ローカル開発時（`APP_ENV=local` かつ `ACCESS_GUARD=dev_headers`）のみ `X-Dev-*` ヘッダーを受け付ける。

## 理由

- 認証方式（Entra ID 等）と認可・職務分掌（SoD）ロジックを分離し、テストの容易性と差し替え性を確保するため。
- 本番・ステージング環境で開発用ヘッダー認証が誤って有効化されないよう起動時バリデーションで遮断する。

## 見直し条件

Entra ID などの本番 IdP 連携を実装するとき（`RequestContext` の実装のみ差し替える）。
