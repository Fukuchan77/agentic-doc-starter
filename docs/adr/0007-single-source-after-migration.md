# ADR-0007: 移管後も単一ソースを維持する構成

## 判断

FastAPI（`services/api`）の Pydantic モデルを契約の唯一の真実（SSOT）とし、OpenAPI・SSE スキーマと TypeScript 型を `packages/schemas/src/generated/` へ自動生成する。

## 理由

- Python バックエンドと TypeScript フロントエンド／ワーカー間の型ズレを CI の差分検査で機械的に検出できる。
- 金額表現（10 進文字列）やエラーコードなどの重要な不変条件を一箇所で管理できる。

## 見直し条件

サービス間通信を gRPC / Protobuf 等の別スキーマ言語へ全面移行するとき。
