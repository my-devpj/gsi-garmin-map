# Customization & Development Guide (`gsi-garmin-map`)

> 🇯🇵 **日本語** | 🇺🇸 **[English](CONTRIBUTING.en.md)**

本プロジェクトは個人の趣味として制作・公開しているため、Issue / Pull Request の個別対応やマージ管理は基本的に行っておりません。
**MIT ライセンスの範囲で自由に Fork・改造・機能拡張する際の開発メモ**として本ガイドをご活用ください。

---

## 開発環境のセットアップ

```bash
git clone https://github.com/my-devpj/gsi-garmin-map.git
cd gsi-garmin-map
python tools/setup_mkgmap.py     # vendor/mkgmap/ へ mkgmap を取得（Java 17+ 必須）
python tests/verify_skeleton.py  # 単体回帰テスト
```

`mkgmap.jar` を別ディレクトリに置いている場合は環境変数 `MKGMAP_JAR=/path/to/mkgmap.jar` でも指定できます。

---

## スタイル・TYP 調整ワークフロー（重要）

Garmin ウォッチ（特に Fenix 8）は同一 `FAMILY_ID` の `.typ` をキャッシュするため、**Type ID や XPM を変更して実機検証する際は `--preview` を使うか、転送後にウォッチを再起動してください**：

```bash
# 1. 回帰テスト & mkgmap スタイル構文チェック（警告 0 件を維持）
python tests/verify_skeleton.py
java -jar vendor/mkgmap/mkgmap-*/mkgmap.jar --style-file=work/test_style --check-styles

# 2. Preview 版ビルド（自動で _p01.._pff 連番＋専用 FID を割り当て）
python -m compiler.img_builder 上高地 --preview

# 3. .img 内部構造（6層 draw-priority / transparent / CP932）を検証
python tests/inspect_img.py output/img/takayama_07_02_kamikouchi_p01.img
```

ブラウザ UI でも `http://127.0.0.1:8766/?dev=1` を開くとヘッダーに Preview モード切替が表示されます。

---

## 改造・拡張時の設計メモ

1. **外部 Python 依存を増やさない**：Windows 11 / macOS / Linux のいずれでも `pip install` なしで動くよう、標準ライブラリのみで実装しています。
2. **Single Source of Truth**：Garmin Type ID・スタイル・TYP はすべて `compiler/type_registry.py` を起点に自動生成されます（`work/style/` や `.txt` の直接編集は上書きされます）。
3. **実機知見の参照**：Fenix 8 実機で検証済みの挙動（6層 2パス `draw-priority`、`solid_open` 2× XPM、`CodePage=932`、全国共通 459 国道 TYP、既存 Type ID 凍結ルール、標準型 `0x38+` 非描画など）は [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) にまとめてあります。
4. **地理院タイルへの配慮**：タイル取得のキャッシュ機構とレート制限（`mvt_decoder.py`）、および出典表記（`出典:国土地理院(地理院地図Vectorを加工)`）は維持してください。
5. **実機確認のコツ**：同一図郭の `.img` を差し替えた場合は、USB 切断後にウォッチを一度再起動するとキャッシュ残骸がクリアされ最新版が確実に反映されます。
