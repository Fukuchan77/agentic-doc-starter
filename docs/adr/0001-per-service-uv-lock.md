# ADR-0001: サービスごとの独立した `uv.lock`

## 判断

`services/api` と `services/doc` はそれぞれ独立した `.python-version`・`pyproject.toml`・`uv.lock` を保持し、Python ワークスペース統合を行わない。

## 理由

- Document Service（Docling / OCR / PDFium）と Agent API（FastAPI / Pydantic AI）は依存ツリーやネイティブバイナリ更新サイクルが大きく異なる。
- 独立ロックにより、一方の脆弱性修正やアップグレードが他方へ波及しない。

## 見直し条件

両サービス間で多数の社内共通 Python パッケージを共有し、ロック同期コストが分離の利点を上回ったとき。
