HEAD: 39716be8edc9cf80910a44eb251e8b7c8221ade51682b4aa8da49f9b4d7424c0

## Critique
### [HIGH] 禁止オリジンのモデル ID がコレクション内で依然として gate を通過する (prior: stands)
**Location**: scripts/forbid-model-ids.sh:95-97
**Issue**: `MODEL_FAMILIES` が禁止モデルの主要な識別子を網羅せず、`apps/`・`packages/`・`services/` 内の配列・マップ・JSON/YAML/TOML コレクションに置いた `bge`、`glm`、`kimi`、`yi`、および実在形式の `qwen/Qwen…` を検出できません。  
**Evidence**: `MODEL_FAMILIES='...|qwen[0-9]|deepseek|mistral-...'` には `bge-`、`glm-`、`kimi`、`yi-`、`baai/` がなく、`qwen[0-9]` は `qwen/Qwen2.5-…` に一致しません。`check-origin-policy.py:42-50` は設定ファイルだけを検査するため、たとえば `apps/x/models.ts` の値は補完的に検査されません。これは、全モデル・Embedding を欧米日オリジンに限定し、3 つの正本外へのモデル ID リテラルを禁じる `.sdd/memory/constitution.md:35-45`、およびモデル ID gate を `apps/`・`packages/`・`services/` に適用する `AGENTS.md:46-47` と spec の 10.1（`specs/agentic-doc-starter-foundation/spec.md:241`）に反します。  
**Confidence**: high  
**Proof**: 次を実行すると現在の gate は `OK`・終了コード 0 になります。  
```sh
tmp="$(mktemp -d)"
mkdir -p "$tmp/apps/x"
printf 'const models = ["BAAI/bge-m3", "qwen/Qwen2.5-7B-Instruct"];\n' > "$tmp/apps/x/models.ts"
bash scripts/forbid-model-ids.sh --root "$tmp"
```
**Fix**: `MODEL_FAMILIES` を `check-origin-policy.py` の禁止トークンと整合させ、大小文字を区別せず `bge-`、`baai/`、`glm-`、`kimi`、`yi-`、`qwen/` 形式などを検出するよう拡張してください。TS/Python の配列・辞書、JSON/YAML/TOML の flow/block collection ごとに、禁止モデル ID が終了コード 1 になる回帰テストも追加してください。

### [LOW] 拡張されたコード正規表現がコメント中の説明まで実行可能なモデル ID として拒否する
**Location**: scripts/forbid-model-ids.sh:96
**Issue**: `CODE_PATTERN` が代入・コレクション値かを判別せず任意の引用符からモデル名断片を検出するため、コメント中の説明的なモデル名でも gate が失敗します。  
**Evidence**: `CODE_PATTERN='["'\''`][a-zA-Z0-9_./:${}-]*('"$MODEL_FAMILIES"')'` には代入・値・コメントを区別する条件がありません。一方、spec 10.1 は検出対象を「`代入形式のモデル ID リテラル`」と定めています（`specs/agentic-doc-starter-foundation/spec.md:241`）。  
**Confidence**: medium  
**Proof**: 次を実行すると、実行時のモデル指定を含まないコメントだけで gate が終了コード 1 になります。  
```sh
tmp="$(mktemp -d)"
mkdir -p "$tmp/apps/x"
printf '// Historical note: "granite4.2:8b" was evaluated here.\n' > "$tmp/apps/x/info.ts"
bash scripts/forbid-model-ids.sh --root "$tmp"
```
**Fix**: 少なくともコメント専用行を事前に除外し、そのケースが終了コード 0 になるテストを追加してください。コレクション値の検出は維持しつつ、必要なら言語別の代入・配列・辞書構文に限定したパターンへ分けてください。

## Verdict
REQUEST_CHANGES
## Adjudication

| 指摘 | 判断 | 根拠 |
|------|------|------|
| [HIGH] 禁止オリジンのモデル ID が gate を通過する（`scripts/forbid-model-ids.sh`） | stands | `apps/x/models.ts` の `"BAAI/bge-m3"`・`"qwen/Qwen2.5-7B-Instruct"` は、配列でも単独の代入でも `OK`（exit 0）。コレクション構文固有ではなく `MODEL_FAMILIES` の不足で、`HEAD` の正規表現にも同じ不足がある。spec 10.1 と憲章の「正本以外にモデル ID を書かない」に反する |
| [LOW] コメント内の引用符つきモデル名で gate が失敗する | stands（フォローアップ） | `// ... "granite4.2:8b" ...` の 1 行だけで exit 1。`CODE_PATTERN` から `[:=]` の条件を外した今回の是正で生じた誤検知 |

判定: **NO-GO**（`REQUEST_CHANGES` — HIGH 1 件が成立）。検出範囲の指摘に対する是正と再レビューは 2 回に達したため、追加の是正はせず利用者の判断を待つ。
