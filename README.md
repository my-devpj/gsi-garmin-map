# GSI Garmin Map (`gsi-garmin-map`)

**🇯🇵 日本語 README** | [🇺🇸 English README](README.en.md)

国土地理院の **地理院地図 Vector（`experimental_bvmap` ZL14 PBF）** を、公式標準地図スタイル（`std3.json`）および公式地図記号スプライト（`std.png` / `std.json`）に基づいて **Garmin スマートウォッチ向け `.img` 地図** へ変換するクロスプラットフォーム・コンパイラ＆ブラウザ UI ツールです。

実機検証（DUT）：**Garmin Fenix 8 (51mm / AMOLED, 454×454px)**
姉妹ツール：**[gsi-garmin-map-viewer](https://github.com/my-devpj/gsi-garmin-map-viewer)**（生成した `.img` を PC ブラウザ上で実機転送前にプレビューできるビューワ）

> **English Summary**: A zero-external-Python-dependency compiler and local web UI that converts Japan's official GSI Vector Map tiles (`experimental_bvmap`) + `std3.json` + official 117 map symbol sprites into lightweight, multi-layer Garmin `.img` topographic maps (using `mkgmap` as the binary encoder). Supports both **Japanese (`--lang ja`, CP932)** and **English/Romaji (`--lang en`, pure ASCII CP1252, `FID=7782`)** for Non-APAC / US / EU Garmin watches without Japanese fonts!
>
> ```bash
> git clone https://github.com/my-devpj/gsi-garmin-map.git && cd gsi-garmin-map
> python tools/setup_mkgmap.py
> python -m compiler.img_builder kamikouchi --lang en   # -> output/img/takayama_07_02_kamikouchi_en.img
> python server/server.py                               # Local browser UI (switch JP / EN in header)
> ```

## 実機表示ギャラリー（Garmin Fenix 8 / 51mm AMOLED・120m スケール）

| 上高地・河童橋（山岳・等高線・梓川・小梨平） | 上高地・田代橋（河川中州・遊歩道・ウエストン碑） |
| :---: | :---: |
| <img src="docs/images/fenix8_kamikochi_kappabashi.jpg" width="360" alt="Fenix 8 上高地・河童橋 120m" /> | <img src="docs/images/fenix8_kamikochi_tashirobashi.jpg" width="360" alt="Fenix 8 上高地・田代橋 120m" /> |
| **鎌倉高校前駅・国道 134 号（海岸・江ノ電・路地網）** | **東京湾岸・有明ＪＣＴ（6 層立体交差・地下トンネル）** |
| <img src="docs/images/fenix8_kamakura_r134.jpg" width="360" alt="Fenix 8 鎌倉高校前駅 120m" /> | <img src="docs/images/fenix8_ariake_jct.jpg" width="360" alt="Fenix 8 有明JCT 120m" /> |

### ブラウザ UI（`server/server.py`）

![GSI Vector to Garmin .img Browser UI (Kamikochi / Northern Alps)](docs/images/web_ui_kamikochi.jpg)
*全国 4,434 図郭を地理院標準地図からクリック選択して `.img` を生成（上高地：高山 7-2 図郭）*

---

## 主な特徴

- **外部 Python 依存ゼロ**：Python 3 標準ライブラリのみ（`pip install` 不要、Windows 11 / macOS / Linux 対応）
- **全国 1:25,000 図郭カタログ内蔵**：全国 130 区分・4,434 図郭をブラウザ上の**地理院標準地図インタラクティブマップ**からクリック選択
- **単体生成 ＆ 複数図郭の結合生成**：`<総図名>_<号>_<番>_<よみ>.img`（例：鎌倉 `1.58 MB`、東京南部 `1.62 MB`、上高地 `2.12 MB` ※全国 459 国道おにぎり共通 TYP 約 0.5 MB 込み）の単体出力のほか、隣接する複数図郭（例：上高地＋周辺 8 図郭の 3×3 計 9 図郭でも約 `14 MB`）を 1 本の `.img` に結合可能
- **6層透過オーバーレイ構造（1ファイル完結・2パス平面交差対応）**：`draw-priority` 26（地形・建物・トンネル）→ 27（地上全道路の外枠＋細街路）→ 28（地上一般道の白中塗り・ラベル）→ 29（地上幹線道路［高速/国道/県道］の色中塗り・鉄道）→ 30（高架・跨道橋）→ 31（多層 JCT 上層）を 1 本の `.img` に統合し、Mapbox GL 同等のシームレスな平面交差点・立体交差・ボックスカルバート・2×オープンエンド高架橋を Fenix 8 実機で再現
- **公式 117 地図記号 ＋ 全国 459 国道おにぎり標識（Day / AMOLED Night 両対応）**：`std.png` からアルファ透過付き XPM を自動生成。国道 1〜507 号（全 459 路線）の番号入り青おにぎり XPM（4 色 2-bit 軽量版）を全 `.img` 共通の `FID=7781` TYP へ収録しているため、複数図郭の `.img` をウォッチへ何枚同時導入してもすべてのおにぎりが衝突・欠落なく表示されます
- **Shift_JIS（`code-page=932`）日本語 ＆ English / Romaji（`code-page=1252`）両対応**：
  - 日本語版（`--lang ja`・`FID=7781`）：`〇〇ＰＡ`・`〇〇ＪＣＴ` 等の大文字英字、等高線標高（`50 M`）、標高点・三角点数値（`• 1505`, `△ 3190.0`）を正確に表示
  - 英語／ローマ字版（`--lang en`・`FID=7782`・`*_en.img`）：地理院 PBF 内蔵の公式よみがな（`kana`）と国土地理院「[地名等の英語表記規程](https://www.gsi.go.jp/kihonjohochousa/multilingual.html)」（令和 8 年 3 月改正・国地達第 5 号）に準拠した音拍数ルール・追加／置換方式・`n-` ハイフン規則により、外部依存ゼロで自動変換（例：`上高地 → Kamikochi`, `田代橋 → Tashiro Br.`, `舞浜大橋 → Maihama-ohashi Br.`, `梓川 → Azusa River`, `立山 → Mt. Tateyama`, `霞沢岳 → Mt. Kasumizawa`, `有明ＪＣＴ → Ariake JCT`, `千代田区 → Chiyoda City`）。日本語フォント非搭載の海外版（北米・欧州版）Garmin でも文字化けゼロで表示でき、MapID オフセット分離により日本語版と同一ウォッチへ同時導入・切替も可能です

---

## 必要環境

- **Python 3.10+**（標準ライブラリのみ）
- **Java 17+**（OpenJDK / Temurin 等、`mkgmap` 実行用）
- **`mkgmap`**（GPL の外部ツールのため本リポジトリには同梱していません。下のセットアップコマンドで 1 発取得できます）

---

## クイックスタート（Windows 11 / macOS / Linux）

### 1. リポジトリ取得 ＆ `mkgmap` セットアップ

```bash
git clone https://github.com/my-devpj/gsi-garmin-map.git
cd gsi-garmin-map
python tools/setup_mkgmap.py
```

> すでに `mkgmap.jar` をお持ちの場合は、環境変数 `MKGMAP_JAR=/path/to/mkgmap.jar` を設定するだけでも利用できます。

### 2. ブラウザ UI を起動して `.img` を生成（推奨）

```bash
python server/server.py
```

自動的にブラウザで `http://127.0.0.1:8766/` が開きます（自動起動しない場合は `--no-browser`、ポート変更は `--port 8766`）。

- **🗺️ 地図から選択**：地理院標準地図の背景上に全国 4,434 図郭のグリッドを表示。クリックで単体生成、**Shift + クリック**（または「クリックで複数選択」ON）で複数図郭をまとめて結合生成／個別一括生成できます。
- **🗾 全国 130 区分 / 📋 図郭リスト / 🔍 検索**：図郭名・よみがな・ローマ字・`高山 7-2` 形式で検索、全 4,434 図郭のページング閲覧に対応。
- **⚙️ ライブ進捗＆ジョブキュー**：タイル取得数・6層コンパイル進捗をリアルタイム表示。ビルド中もブラウザ操作やタブを閉じても安全です。
- **📁 出力 `.img` 管理**：生成ファイルのダウンロード・削除・出力フォルダを開く（Explorer / Finder 両対応）。

### 3. CLI から直接生成

```bash
# 単一図郭（図名・公式索引・ローマ字名・内部IDのいずれも指定可 → output/img/takayama_07_02_kamikouchi.img）
python -m compiler.img_builder 上高地
python -m compiler.img_builder 高山:7-2
python -m compiler.img_builder takayama_07_02_kamikouchi

# 英語・ローマ字版（海外版 Garmin 向け CP1252 / FID=7782 → output/img/takayama_07_02_kamikouchi_en.img）
python -m compiler.img_builder kamikouchi --lang en
python -m compiler.img_builder kamakura --lang en

# 複数図郭を 1 本の .img に結合（例：上高地＋穂高岳）
python -m compiler.img_builder --bundle 上高地 穂高岳 --out output/img/kamikochi_hotaka.img

# キャッシュ済み PBF のみでオフラインビルド
python -m compiler.img_builder 上高地 --offline

# 開発・スタイル検証用 Preview 版（_p01.._pff 連番＆専用 FID 自動採番）
python -m compiler.img_builder 上高地 --preview
```

---

## Garmin Fenix 8 (51mm AMOLED) への導入手順

1. Fenix 8 を USB ケーブルで PC へ接続（MTP モード）。
2. `output/img/` に生成された `.img` を、ウォッチ内部ストレージの **`/Garmin/`** フォルダへコピー。
   - 複数図郭を個別の `.img` のままコピーしても、全国 4,434 図郭 × 6 層に重複しない 8 桁 MapID を割り当てているため衝突しません（同一図郭の古い版は削除してから入れ替えてください）。
3. USB ケーブルを外した後、**ウォッチ本体を一度「電源オフ → 電源オン（再起動）」** してください。
   - 既存の `.img` を差し替えた場合、USB 切断直後は Fenix 8 側のキャッシュに旧版の断片が残ることがあり、再起動することで最新版が確実に反映されます。
4. ウォッチ本体で以下を設定：
   - **地図レイヤー > その他の地図** で `GSI Standard Map` を **ON**（必要に応じて既存の TopoActive / Japan DKG Map を OFF）。
   - **地図テーマ** を **「なし（None）」** に設定（Garmin 標準テーマによる TYP 色・アイコン上書きを防ぎ、地理院地図の配色をそのまま表示します）。

---

## ディレクトリ構成

| パス | 役割 |
|---|---|
| `compiler/config.py` | FID/PID、Shift_JIS (CP932)、6層 `draw-priority`（26/27/28/29/30/31）、Fenix 8 AMOLED プロファイル |
| `compiler/naming.py` | 全国 130 総図ローマ字マップ＋ヘボン式かな変換（4,434 図郭の一意 ASCII ファイル名生成） |
| `compiler/romaji_labels.py` | ゼロ依存 地理院公式 `kana` → 英語／ローマ字 ASCII ラベル変換器（`--lang en` / 海外版 Garmin 向け） |
| `compiler/type_registry.py` | **単一マスター定義**：地理院全レイヤー → Garmin Type ID（国道番号固定 ID 含む）・描画順・分類器 |
| `compiler/typ_generator.py` | `MasterRegistry` + `std.png` から Garmin TYP (`.txt`) を全自動生成（2×オープンエンド高架橋・トンネル・番号入り国道おにぎり・Day/Night） |
| `compiler/mkgmap_style_gen.py` | `MasterRegistry` から 1対1 の `mkgmap` スタイルを自動生成 |
| `compiler/png_reader.py` | ゼロ依存 RGBA PNG デコーダ・バイリニア拡大縮小・透過付き XPM 量子化器 |
| `compiler/mvt_decoder.py` | ゼロ依存 MVT v2 (Protobuf) デコーダ＆キャッシュ付きタイル取得 |
| `compiler/style_engine.py` | `std3.json` 高速索引評価エンジン |
| `compiler/osm_emitter.py` | PBF → 6層分離（地形/トンネル・2パス道路外枠・地上一般道中塗り/ラベル・地上幹線中塗り/鉄道・高架lv1・JCT上層lv2）正規化 `.osm` 生成器 |
| `compiler/img_builder.py` | 単体／結合／Preview 連番 `.img` 統合ビルダー CLI |
| `server/server.py` | Win11 / macOS / Linux 共通ローカルブラウザ UI サーバー (`:8766`) |
| `server/ui.html` | ゼロ外部 CDN インタラクティブ図郭マップ＆ビルド管理 UI |
| `tools/setup_mkgmap.py` | `mkgmap` 自動ダウンロード＆展開スクリプト |
| `tests/verify_skeleton.py` | 型定義・命名・分類器の回帰テスト |
| `tests/inspect_img.py` | `.img` FAT サブファイル＆ `TRE` ヘッダ（`draw-priority` / `transparent`）検査ツール |
| `docs/ARCHITECTURE.md` | 詳細設計書＆ **Fenix 8 実機知見まとめ** |

---

## 今後の妄想

個人的な今後の妄想リストです。MIT ライセンスで公開していますので、本リポジトリをベースにぜひ自由に Fork・改造・機能拡張して楽しんでください（改造時のヒントや実機知見は [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) および [CONTRIBUTING.md](CONTRIBUTING.md) にまとめています）：

- **DEM（数値標高モデル）陰影起伏・3D 標高データ埋め込み**（`mkgmap --dem` + 地理院標高タイル）
- **ZL15 オプション対応**（戸建て等の普通建物 `ftCode=3101` を選択的に取り込む `--detail-buildings` モード）
- **他 Garmin 機種向けプロファイル**（MIP 液晶の Fenix 7 / Enduro / Edge サイクルコンピュータ向け線幅・配色プロファイル）
- **ルーティング（経路探索）対応**（登山道・林道・一般道の Garmin ルーティングネットワーク構築）
- **AMOLED ダークモード（NightXpm）の実機チューニング**

> **メンテナンス方針について**：本プロジェクトは個人の趣味として制作・公開しているものです。Issue や Pull Request の個別対応・マージ管理は基本的に行っておりませんので、あらかじめご了承ください。Fork のうえご自身の用途に合わせて自由にカスタマイズ・再配布していただければ幸いです。

---

## ライセンス・出典

- 本リポジトリのソースコード：[MIT License](LICENSE)
- 地図スタイル・記号・図郭データおよび生成地図の元データ：**出典：国土地理院（地理院地図Vector提供実験を加工して作成）**（詳細は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照）
- バイナリ `.img` エンコードには外部ツール [mkgmap](https://www.mkgmap.org.uk/)（GPL、非同梱）を使用します。
- ※本ツールは個人の非公式プロジェクトであり、国土地理院が作成・提供・保証するものではありません。本リポジトリには生成済みの `.img` 地図データ本体や PBF タイルは含まれておらず、利用時に参照する地理院地図 Vector 提供実験（`experimental_bvmap`）は [国土地理院コンテンツ利用規約](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html) に基づき利用しています。生成した `.img` を不特定多数へ再配布される場合や、基盤地図情報（DEM 等）を組み込む場合は、各自で最新の利用規約および測量法上の手続きをご確認ください。
