# ADR-0011: OpenCV の使用を認める（オリジン限定の例外）

- 状態: 承認済み（2026-12-31、`Fukuchan77`）
- 対象の原則: リポジトリ憲章 1「欧米・日本オリジン限定」

## 判断

`opencv-python-headless`（OpenCV）を、Document Service の直接依存として使う。
憲章の例外手続き（理由・影響範囲・解消条件の記録と人の承認）に従って記録する。
他のライブラリやモデルには、この例外を適用しない。

## 理由

- OpenCV は非営利の [Open Source Vision Foundation](https://opencv.org/about/) が運営し、
  代表と [CEO](https://opencv.org/leadership/) は Gary Bradski と Satya Mallick である。
- [中核の貢献組織](https://github.com/opencv/opencv/wiki/Contributors)には、中国・深圳の研究機関が
  支える OpenCV China がある。一方で Big Vision、Xperience AI も中核であり、
  開発と管理が中国の組織だけに置かれているわけではない。
- 文書解析に使う Docling の表構造解析が OpenCV を必要とする。外すと PDF の表が構造として
  解析されず、表のある請求書の読み取り精度が下がる可能性がある。
- ライセンスは Apache-2.0（配布物に同梱される FFmpeg は LGPL-2.1）。モデルではなく画像処理の
  ライブラリであり、処理は端末内で行う。

開発者ごとの所在地と貢献の割合は確認していない。過去には
[Intel のロシア拠点](https://en.wikipedia.org/wiki/OpenCV)の技術者も主要な貢献者だった。

## 影響範囲

- `services/doc` の依存と lock だけが対象。
- 脆弱性は、他の依存と同じく日次の監査と Dependabot で追う。

## 見直し条件

次のいずれかが起きたら、この例外を見直す。外す場合は表構造解析を無効にし
（`DOCLING_DO_TABLE_STRUCTURE=false`）、直接依存を削除する。

- 運営または中核の開発が、中国やロシアの組織に移る。
- Docling の表構造解析が OpenCV を必要としなくなる、または要件を満たす代替ができる。
- 本番の利用先（クラウドや組織の調達規定）が OpenCV を認めない。
