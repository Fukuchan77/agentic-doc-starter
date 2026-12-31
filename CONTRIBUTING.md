# Contributing Guide

## ブランチ運用とマージ方式

- `main` ブランチへの統合は **merge commit のみ** を許可します（squash / rebase 禁止）。
- 理由: 秘密情報検査（`.gitleaks.toml`）の指紋がコミット SHA に紐付いており、履歴書き換えで追跡が壊れるためです。

## ローカル検証ゲート

PR 作成前に以下を実行し、すべて終了コード 0 であることを確認してください。

```bash
mise run gate
```

## ブランチ保護設定（必須チェック）

GitHub の Branch Protection Rules で、`CI Gate`（`.github/workflows/ci.yml` の `ci-gate` ジョブ）を必須ステータスチェックに設定してください。

設定の確認コマンド:

```bash
gh api repos/{owner}/{repo}/branches/main/protection
```
