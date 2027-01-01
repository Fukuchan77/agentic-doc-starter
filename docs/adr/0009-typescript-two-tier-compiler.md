# ADR-0009: TypeScript 二層コンパイラ構成

## 判断

モノレポ全体では TypeScript 7 を使用するが、`packages/schemas` のみ `openapi-typescript` 互換性のためローカルに `typescript@6.0.3` を固定する。

## 理由

- `openapi-typescript` が TypeScript 6 のコンパイラ API に依存しており、TypeScript 7 では型生成が動作しないため。
- 依存を `packages/schemas` に隔離することで、他パッケージの型検査速度・最新機能への移行を妨げない。

## 見直し条件

`openapi-typescript`（または代替の OpenAPI 型生成器）が TypeScript 7 に正式対応したとき。
