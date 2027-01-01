# Third-Party Notices & Data Attribution

This repository contains original Python/HTML code licensed under the MIT License (see `LICENSE`), together with static style/catalog data derived from public Japanese government open data.

---

## 1. 国土地理院（Geospatial Information Authority of Japan / GSI）

The following files and runtime map tile sources are based on data published by the Geospatial Information Authority of Japan (国土地理院):

- **`assets/styles/std3.json`** — Standard Map vector style specification from [地理院地図Vector](https://maps.gsi.go.jp/vector/data/std3.json)
- **`assets/sprite/std.png` & `assets/sprite/std.json`** — Official map symbol sprites from [gsi-cyberjapan/gsimaps-vector-experiment](https://github.com/gsi-cyberjapan/gsimaps-vector-experiment)
- **`data/zukaku_japan.json` & `data/regions_japan.json`** — 1:25,000 topographic map sheet index (4,434 sheets / 130 regions) compiled from [国土地理院 2万5千分1地形図 図郭緯度経度一覧](https://www.gsi.go.jp/chizuhensyu/zukaku_ido_keido1.html)
- **Runtime PBF vector tiles (`experimental_bvmap`) & UI basemap raster tiles (`std`, `english`)** — Fetched directly by the user at runtime from `https://cyberjapandata.gsi.go.jp/xyz/`

**License / Terms of Use**: [国土地理院コンテンツ利用規約](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html) (Government of Japan Standard Terms of Use v2.0 / compatible with CC BY 4.0).

**Required Attribution**:
> 出典：国土地理院（地理院地図Vector提供実験を加工して作成）
> Source: Geospatial Information Authority of Japan (GSI Vector Map experimental tiles, processed)

**Disclaimer & Scope**:
- This project is an independent, unofficial personal tool and is neither created, endorsed, nor guaranteed by the Geospatial Information Authority of Japan (GSI).
- No compiled `.img` map binaries or raw PBF vector tiles are distributed in this repository. Runtime tiles (`experimental_bvmap`) are experimental vector tiles provided under the [GSI Content Terms of Use](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html) (not official Basic Survey Results under the Survey Act).
- If you redistribute compiled `.img` files publicly or integrate Basic Survey Results such as GSI DEM data, please verify applicable GSI terms and Survey Act requirements yourself.

---

## 2. mkgmap (External Tool — Not Bundled)

This project invokes **[mkgmap](https://www.mkgmap.org.uk/)** externally as a CLI subprocess to encode Garmin `.img` / `.typ` binaries. `mkgmap` is licensed under the **GNU General Public License (GPL v2 / v3)** and is **not redistributed** in this repository. Users download `mkgmap` separately (for example via `python tools/setup_mkgmap.py` or manually from https://www.mkgmap.org.uk/download/).
