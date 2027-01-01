# GSI Garmin Map (`gsi-garmin-map`)

[🇯🇵 日本語 README](README.md) | **🇺🇸 English README**

A zero-external-Python-dependency compiler and local browser UI that converts Japan's official **GSI Vector Map (`experimental_bvmap` ZL14 PBF)**, official standard style (`std3.json`), and official 117 map symbol sprites (`std.png` / `std.json`) into lightweight, multi-layer **Garmin `.img` topographic maps** (using `mkgmap` as the binary encoder).

Hardware-verified on **Garmin Fenix 8 (51mm AMOLED, 454×454px)** — supports both **Japanese (`--lang ja`, CP932)** and **English / Romaji (`--lang en`, pure ASCII CP1252, `FID=7782`)** for Non-APAC / US / EU / Global Garmin watches without Japanese fonts!

> **Companion PC Viewer**: Want to inspect generated `.img` files in your browser before transferring to your watch? Check out the sister repo **[gsi-garmin-map-viewer](https://github.com/my-devpj/gsi-garmin-map-viewer)**.

## Real-Hardware Gallery (Garmin Fenix 8 / 51mm AMOLED · 120m Scale · English Edition)

| Kamikochi · Kappa Bridge (Alpine Contours & Azusa River) | Kamikochi · Tashiro Bridge (Weston Monument & Trails) |
| :---: | :---: |
| <img src="docs/images/fenix8_en_kamikochi_kappabashi.jpg" width="360" alt="Fenix 8 EN Kamikochi Kappa Bridge 120m" /> | <img src="docs/images/fenix8_en_kamikochi_tashirobashi.jpg" width="360" alt="Fenix 8 EN Kamikochi Tashiro Bridge 120m" /> |
| **Kamakura · Route 134 (Coastline, Enoden & Alleys)** | **Tokyo Bay · Ariake JCT (6-Layer Overpass & Tunnels)** |
| <img src="docs/images/fenix8_en_kamakura_r134.jpg" width="360" alt="Fenix 8 EN Kamakura Route 134 120m" /> | <img src="docs/images/fenix8_en_ariake_jct.jpg" width="360" alt="Fenix 8 EN Ariake JCT 120m" /> |

### Local Browser UI (`python server/server.py --en`)

![GSI Vector to Garmin .img English Browser UI (Kamikochi / Northern Alps)](docs/images/web_ui_kamikochi_en.jpg)
*Interactive English UI with official GSI English basemap tiles and bilingual 1:25,000 sheet labels (`Kamikochi / 上高地`, `Hotakadake / 穂高岳`, `Yarigatake / 槍ヶ岳`, etc.)*

---

## Key Features

- **Zero External Python Dependencies**: Uses Python 3 standard library only (no `pip install` needed; cross-platform on Windows 11, macOS, and Linux).
- **Full Japan 1:25,000 Sheet Catalog Built In**: Browse and click-select any of Japan's 130 regions / **4,434 official GSI topographic sheets** on an interactive local browser map.
- **Single-Sheet & Multi-Sheet Bundling**: Output compact single-sheet `.img` files (e.g. Kamakura `1.58 MB`, Tokyo South `1.62 MB`, Kamikochi `2.12 MB` including the universal 459-route TYP) or bundle multiple adjacent sheets (e.g. 9-sheet Kamikochi 3×3 bundle at ~`14 MB`) into one `.img`.
- **6-Layer 2-Pass Vertical Stack (`draw-priority` 26 → 31)**: Stacks opaque terrain/buildings/tunnels (`P26`) → 2-pass ground road outer casings & alleys (`P27`) → ground local road fills & POIs (`P28`) → ground arterial road fills & railways (`P29`) → bridges & overpasses (`P30`) → upper-deck multi-level JCT viaducts (`P31`) into a single `.img` for seamless Mapbox-style flat intersections and accurate 3D overpasses.
- **Official 117 GSI Symbols + All 459 Japan National Route Shields (Day & AMOLED Night)**: Auto-generates alpha-transparent XPM icons from `std.png` plus compact 4-color blue onigiri shields for all 459 active Japan national routes (`Route 1`..`507`), embedded uniformly into the shared TYP so multiple `.img` files installed concurrently never conflict.
- **English / Romaji Mode for Global Garmin Watches (`--lang en`, CP1252, `FID=7782`)**:
  - Automatically converts official GSI PBF `kana` readings into strictly printable ASCII labels conforming to GSI's official *"Rules on English Notation of Geographical Names, etc."* (March 2026 revision: mora-count addition/replacement rules, `n-` hyphenation, `Mt.` / `Lake` / `Cape` prefixes, `City` / `Ward` / `Br.` / `Sta.` / `JCT` suffixes).
  - Zero garbled tofu boxes (`□□□`) on US / EU / Non-APAC Garmin devices that lack Japanese fonts.
  - Uses a separate `FID=7782` and `+5000` MapID offset so Japanese (`FID=7781`) and English (`FID=7782`) editions of the exact same sheet can coexist on the same watch and be toggled in Map Layers.

---

## Requirements

- **Python 3.10+** (standard library only)
- **Java 17+** (OpenJDK / Temurin, required to run `mkgmap`)
- **`mkgmap`** (external GPL tool, not bundled in this repo; fetched automatically via the setup script below)

---

## Quick Start (Windows 11 / macOS / Linux)

### 1. Clone & Fetch `mkgmap`

```bash
git clone https://github.com/my-devpj/gsi-garmin-map.git
cd gsi-garmin-map
python tools/setup_mkgmap.py
```

> Already have `mkgmap.jar`? Just set the environment variable `MKGMAP_JAR=/path/to/mkgmap.jar`.

### 2. Launch the Local Browser UI (Recommended — Full English UI!)

```bash
python server/server.py --en
```

Opens `http://127.0.0.1:8766/?lang=en` directly in English mode (`--no-browser` to disable auto-open, `--port 8766` to change port; you can also switch between Japanese and English anytime in the top-right header).

#### What is a *Zukaku* (図郭 / 1:25,000 Map Sheet)?

Japan's official 1:25,000 topographic maps divide the entire country into a neat rectangular grid of **4,434 sheets** (*zukaku*), each covering roughly **10 km × 11 km** (5′ latitude × 7.5′ longitude). You do **not** need to know any Japanese names or sheet codes—just pan and zoom the interactive map to your destination and click the rectangles covering your hike!

#### Quick Browser UI Walkthrough (Full English UI + GSI English Basemap!)

1. **Switch to English Mode**: Select **`English / Romaji (CP1252)`** in the top-right dropdown (or open `http://127.0.0.1:8766/?lang=en` directly). The entire UI, all 4,434 sheet labels, and the background map tiles automatically switch to **GSI's official English map (`english` tiles)**!
2. **Locate Your Area**: In the **🗺️ Select on Map** tab, pan/zoom to where you are hiking or traveling (use the regional jump buttons across the top: Hokkaido, Kanto, Chubu/Alps, Kansai, Kyushu, Okinawa, etc.).
3. **Single Sheet (~10 × 11 km)**: Click any grid rectangle on the map, then click **⚡ Build .img (EN)** in the right sidebar.
4. **Multi-Sheet Bundle (e.g. a full mountain range)**: Hold **Shift + Click** (or check **Click to multi-select**) to pick adjacent rectangles, then click **📦 Bundle N Sheets into 1 .img**.
5. **Download & Copy**: Click **⬇ Download** or **📂 Open Output Folder** (`output/img/`) and copy the generated `*_en.img` file to `/Garmin/` on your watch.

### 3. Build Directly from the CLI (Popular Japan Destinations)

```bash
# Japanese Alps (Kamikochi / Mt. Hotaka / Mt. Yarigatake)
python -m compiler.img_builder kamikouchi --lang en
python -m compiler.img_builder --bundle kamikouchi hotakadake yarigatake --lang en --out output/img/northern_alps_en.img

# Mt. Fuji / Hakone / Nikko / Kamakura / Tokyo Bay
python -m compiler.img_builder fujisan --lang en
python -m compiler.img_builder hakone --lang en
python -m compiler.img_builder nantaisan --lang en
python -m compiler.img_builder kamakura --lang en
python -m compiler.img_builder toukyounanbu --lang en

# Yakushima (Mt. Miyanoura) / Hokkaido Daisetsuzan (Mt. Asahidake)
python -m compiler.img_builder miyanouradake --lang en
python -m compiler.img_builder asahikawa_03_03_asahidake --lang en

# Japanese edition (default, CP932, FID=7781)
python -m compiler.img_builder 上高地
python -m compiler.img_builder 高山:7-2

# Offline rebuild using cached PBF tiles only
python -m compiler.img_builder kamikouchi --lang en --offline
```

---

## Installing on Garmin Fenix 8 (51mm AMOLED)

1. Connect your Fenix 8 to your PC via USB (MTP mode).
2. Copy the generated `.img` file(s) from `output/img/` into **`/Garmin/`** on the watch storage.
   - Each of the 4,434 sheets × 6 layers × 2 languages has a unique non-colliding 8-digit MapID, so you can install multiple sheets (and even both JA and EN editions) side by side. When updating the same sheet, remove the older `.img` first.
3. Disconnect USB, then **power off and power back on (reboot) the watch once** so Fenix 8 flushes any cached map tiles/TYP entries.
4. On the watch:
   - Go to **Map Layers > Additional Maps** and enable **`GSI Standard Map EN`** (or `GSI Standard Map`), disabling built-in TopoActive if desired.
   - Set **Map Theme** to **None** so the watch preserves GSI's exact TYP colors and custom symbols.

---

## Repository Layout

| Path | Role |
|---|---|
| `compiler/config.py` | FID/PID (`7781` JA / `7782` EN), CP932/CP1252, 6-layer `draw-priority` (26–31), Fenix 8 AMOLED profile |
| `compiler/naming.py` | Complete 130-region Romaji map + Hepburn converter (4,434 unique ASCII sheet filenames) |
| `compiler/romaji_labels.py` | Zero-dependency GSI 2026-compliant Japanese `kana` → English/Romaji ASCII label formatter |
| `compiler/type_registry.py` | Single source of truth: GSI layers → Garmin Type IDs (including 459 route shields) & classifiers |
| `compiler/typ_generator.py` | Auto-generates Garmin TYP (`.txt`) from `MasterRegistry` + `std.png` (Day/Night XPMs) |
| `compiler/mkgmap_style_gen.py` | Auto-generates 1-to-1 `mkgmap` style rules from `MasterRegistry` |
| `compiler/png_reader.py` | Zero-dependency RGBA PNG decoder, bilinear resizer, and alpha XPM quantizer |
| `compiler/mvt_decoder.py` | Zero-dependency MVT v2 (Protobuf) decoder & cached tile fetcher |
| `compiler/style_engine.py` | Indexed `std3.json` rule evaluation engine |
| `compiler/osm_emitter.py` | PBF → 6-layer normalized `.osm` emitter (terrain, casings, fills, arterials, bridges, JCTs) |
| `compiler/img_builder.py` | Single / multi-sheet bundle / preview `.img` compiler CLI |
| `server/server.py` & `server/ui.html` | Cross-platform zero-CDN local browser UI server (`:8766`) |
| `tools/setup_mkgmap.py` | Automatic `mkgmap` downloader & extractor |
| `tests/verify_skeleton.py` | Type registry, Romaji/English rules, naming, and classifier regression tests |
| `tests/inspect_img.py` | Binary `.img` FAT & `TRE` header (`draw-priority` / `transparent`) inspector |
| `docs/ARCHITECTURE.en.md` | Detailed architecture & **Fenix 8 real-hardware findings** (Japanese: `docs/ARCHITECTURE.md`) |

---

## Future Wishlist

Personal ideas for future exploration — since this project is MIT-licensed, feel free to fork, customize, and build any of these yourself (customization hints and real-hardware findings are documented in [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md) and [CONTRIBUTING.en.md](CONTRIBUTING.en.md)):

- **DEM elevation & hillshading** (`mkgmap --dem` + GSI DEM tiles)
- **Optional ZL15 individual buildings** (`--detail-buildings` for residential footprints `ftCode=3101`)
- **Additional Garmin device profiles** (MIP displays like Fenix 7 / Enduro, Edge cycling computers)
- **Routable trail & road network**
- **Real-hardware AMOLED NightXpm dark-mode tuning**

> **Maintenance Policy**: This is a personal hobby project. I generally do not actively review, triage, or merge external Issues or Pull Requests. You are very welcome to fork, customize, and redistribute freely under the MIT License!

---

## License & Attribution

- Source code in this repository: [MIT License](LICENSE)
- Map style, symbol sprites, sheet catalog, and runtime vector tile data: **Source: Geospatial Information Authority of Japan (GSI Vector Map experimental tiles, processed)** — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for details.
- Binary `.img` encoding uses [mkgmap](https://www.mkgmap.org.uk/) (GPL, not bundled).
- *Disclaimer*: This is an independent, unofficial personal tool and is neither created, endorsed, nor guaranteed by GSI. No compiled `.img` binaries or raw PBF vector tiles are distributed in this repository. Runtime tiles (`experimental_bvmap`) are accessed under the [GSI Content Terms of Use](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html). If you redistribute compiled `.img` maps publicly or incorporate Basic Survey Results (such as GSI DEM), please verify applicable GSI terms and Survey Act requirements yourself.
