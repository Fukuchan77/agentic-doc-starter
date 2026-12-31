# ADR-0003: PR 統合は merge commit のみ

## 判断

`main` ブランチへの統合は merge commit のみに限定し、squash merge・rebase merge を禁止する。

## 理由

- `.gitleaks.toml` などの秘密情報検査の指紋（fingerprint）はコミット SHA に紐付く。
- squash や rebase で SHA が書き換わると既存の検査結果や例外追跡が無効になる。

## 見直し条件

秘密情報検査ツールがコミット SHA 非依存の指紋方式へ移行し、履歴の線形化要件が優先されたとき。
