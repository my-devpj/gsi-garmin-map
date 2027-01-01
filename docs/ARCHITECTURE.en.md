# GSI Garmin Map Architecture & Fenix 8 Real-Hardware Findings

> 🇯🇵 **[日本語](ARCHITECTURE.md)** | 🇺🇸 **English**

This document records the overall architecture of `gsi-garmin-map`, its Garmin Type ID space allocation, and every device-specific behavior and constraint empirically verified on **Garmin Fenix 8 (51mm / AMOLED, 454×454px)**. Use it as a technical reference when extending features or adding profiles for other Garmin devices.

---

## 1. Design Philosophy (Single Source of Truth)

Hand-maintaining `mkgmap` style files against Japan's official GSI Vector Map (`experimental_bvmap` ZL14 PBF), its Standard Map style `std3.json` (~2,300 leaf rules), and its official symbol sprite sheet `std.png` (118 icons) is impractical.

Instead, **`MasterRegistry` in Python (`compiler/type_registry.py`) acts as the single source of truth**, deterministically generating every downstream artifact in 100% sync:

1. **6-Layer Split OSM XML (`compiler/osm_emitter.py`)**: Decodes each MVT v2 tile once and splits features by physical vertical hierarchy and 2-pass road rendering (outer casings / local fills / arterial fills) into up to 6 `.osm` files (converting MVT CW outer / CCW inner rings into OSM `multipolygon` relations for water/building holes, while collecting all national route numbers present).
2. **1-to-1 `mkgmap` Style (`compiler/mkgmap_style_gen.py`)**: Zero default-style inheritance — purely machine-generated `gsi_cls=<id> [0xXXXXX resolution R]` rules (automatically converting index contour elevations via `${gsi_ele|conv:m=>ft}` and adding `rnum_<N>` rules for detected national routes).
3. **Custom TYP (`compiler/typ_generator.py`)**: Auto-generates `[_drawOrder]`, 32×32 polygon hatches, 32×H road/rail/tunnel/weir/contour XPMs, 2-pass ground road outer casings (`0x10700..0x1070e`), all 117 official map symbols (15-level alpha `DayXpm` + auto-inverted AMOLED `NightXpm`), numbered blue national route shield ("onigiri") XPMs (`32×28px` with centered bold white digits), and `1×1` transparent text-label types from `MasterRegistry` + `std.png`.
4. **Binary Packing (`compiler/img_builder.py`)**: Compiles each of the 6 layers independently via `mkgmap` (with ascending `draw-priority` 26–31 + `--transparent`), then packs all subtiles + shared TYP into **one single `gmapsupp.img`**.

---

## 2. 6-Layer Transparent Overlay Stack (2-Pass Flat Intersections, Overpasses & Tunnels)

Within a single Garmin `.img` layer, polylines lack a global Z-order, and standard bordered vector lines (`LineWidth+BorderWidth`) draw casing and fill per segment — causing closed gray border walls across intersections, white local streets poking over red national / yellow prefectural highways, and elevated viaducts dipping beneath surface roads (even in commercial Japan Garmin maps).

Using GSI's `lvOrder`, road hierarchy (arterial vs. local), tunnel attribute (`ftCode=2704`), and **Mapbox GL-style 2-pass rendering (all ground road casings `P27` → local road fills `P28` → arterial road fills `P29`)**, this compiler stacks **6 vertical sub-maps inside one `.img`** (staying within Garmin TRE's valid `draw-priority` range `0..31`):

| Layer | MapID Base | `draw-priority` | `transparent` | Contents |
|---|---|---:|---|---|
| **Layer Base** (`lv_base`) | `70000001+` | **26** | `False` (opaque) | Background `0x4b`, all polygons (water/buildings/wetlands/etc.), contours, shorelines, rivers, cliffs, weirs, boundaries, **underground tunnels (`0x10615..0x10618`)**, **ground expressway ramps (`road_exp_narrow`, `lvOrder<=0`)** |
| **Layer 0 Casing** (`lv0_casing`) | `75000001+` | **27** | `True` | **2-pass gray outer casings for all ground roads (`0x10700..0x1070e`, borderless width `w+2`)**, narrow alleys (`road_alley`, `0x10610`) |
| **Layer 0 Fill** (`lv0`) | `73000001+` | **28** | `True` | **Borderless white fills for ground local roads (width `w`)**, trails, garden paths, stairs, all POI icons & text labels |
| **Layer 0 Major Fill** (`lv0_major`) | `74000001+` | **29** | `True` | **Borderless color fills for ground arterials (expressways / national / prefectural roads, width `w`)**, surface railways |
| **Layer 1** (`lv1`) | `71000001+` | **30** | `True` | Bridges & overpasses (`lvOrder == 1`, `solid_open` XPM with widened bridge parapets) |
| **Layer 2** (`lv2`) | `72000001+` | **31** | `True` | Upper-deck multi-level JCT viaducts (`lvOrder >= 2`, `solid_open` XPM) |

- Empty layers (e.g., `lv1`/`lv2` on mountainous sheets without viaducts) are automatically skipped.
- The English/Romaji edition (`--lang en`) uses **`FID=7782`, `CodePage=1252`, `GSI_EN__.TYP`, and a `+5000` MapID offset** across all layers, allowing Japanese and English builds of the exact same sheet to coexist cleanly on one Fenix 8. Label transliteration is handled by `compiler/romaji_labels.py` following GSI's March 2026 *"Rules on English Notation of Geographical Names, etc."*
- Each single 1:25,000 sheet compiles to ~**1.0–2.2 MB** (including the `539 KB` universal 459-route TYP: Kamakura `1.58 MB`, Tokyo Nanbu `1.62 MB`, Kamikochi `2.13 MB`), and a 3×3 **9-sheet alpine bundle** centered on Kamikochi is only ~**14.2 MB**.

---

## 3. Garmin Type ID Allocation (`FID=7781` JA / `FID=7782` EN)

Extended Garmin types `0x1XXYY` must satisfy `mkgmap`'s subtype limit `YY <= 0x1f` (32 entries per high-byte block).

### 3.1 Polygons (14 Types / `[_drawOrder]`)
| DrawOrder | Type ID | `gsi_cls` | Feature |
|---:|---|---|---|
| 1 | `0x4b` | `bg_land` | Land background (Day `#FFFFFF` / Night `#101216`) |
| 2 | `0x10101` | `waterarea` | Ocean, rivers, lakes (`#BED2FF`) |
| 3 | `0x10102` | `waterarea_island` | Water cutouts (islands / sandbars) |
| 3 | `0x10103..106` | `landform_*` | Wetlands (`minus`), permanent snow / gravel (`dot`) |
| 4 | `0x10107..108` | `wstructure_*` | Dam & pier area footprints |
| 5 | `0x10109..10d` | `bldg_*`, `structure_area` | Normal / solid (`ltrb`) / tall (`cross`) / wallless buildings & structures |

### 3.2 Lines (86 Types)
| Type Block | Layer | Category | Notes |
|---|---|---|---|
| `0x18`, `0x1f`, `0x26..0x28`, `0x33` | Base (26) | Shorelines, narrow streams, embankments, canals, ferry lanes | Standard non-routable lines |
| `0x20..0x25` | Base (26) | Contours & depth contours (aux / minor / major) | `0x22`/`0x25` converted `m => ft` for meter display; 2:1 ratio via `LineWidth=1` vs `32×1` XPM |
| `0x29..0x2b`, `0x31..0x32`, `0x34` | Base (26) | Powerlines, building outlines, structure lines, cliffs | Standard non-routable lines |
| `0x1c..0x1e` | Base (26) | Prefecture / municipal / special boundaries | Purple dot-dash / two-dot-dash XPM |
| `0x10500..0x10502` | lv2 (31) | Upper-deck expressway JCTs (wide/mid/narrow) | `solid_open` 2× XPM (no endpoint caps) |
| `0x10503..0x1050e` | lv1 (30) | Bridges & overpasses (exp/nat/pref/gen) | `solid_open` 2× XPM (+2px bridge parapet, no endpoint caps) |
| `0x10510..0x1051a` | lv0_major/lv1/Base | Platforms (`solid_open`), JR/private rail, sidings, tunnels (`#C8A03C`) | JR 32×6 striped & private single-tick XPM |
| `0x10600..0x1060a` | lv0_major (29) | Ground arterial road fills (exp/nat/pref) | Borderless pure fill (2-pass open intersections) |
| `0x1060c..0x10614` | lv0 (28) / Casing (27) | Ground local fills, alleys, stairs, trails, garden paths | Borderless white local fills; alleys placed in `P27` |
| `0x10615..0x10618` | Base (26) | Road tunnels ×4 (exp/nat/pref/gen) | `std3.json`-faithful 2-opaque-color dashed-rail XPM |
| `0x10619..0x1061f` | Base (26) / M0 (29) | Rocks, lake slopes, waterfalls, tidal flats, **weirs**, **designated mountain trails** | Weirs (`32×13` centered solid + right dash XPM); pref/nat footpaths (yellow/pink halo + center dash XPM) |
| `0x10700..0x1070e` | Casing (27) | **2-pass gray outer casings for all 11 ground road tiers** | Borderless solid width `w+2`, seamlessly joined beneath `P28`/`P29` fills |

### 3.3 Points (117 Symbols + 10 Label Types + Numbered National Route Shields)
| Type Block | Contents | Notes |
|---|---|---|
| `0x11000..0x1131f` | All 117 official GSI sprite icons (`std.png`) | 15-level alpha `DayXpm` + auto-inverted `NightXpm` |
| `0x11400..0x11409` | Text labels (city/town/mountain/station/transport/water/facility/elevation/depth/route) | `1×1` transparent icon (reliably renders map text on Fenix 8) |
| `0x11501..0x12f1f` | Numbered national route shields (fixed Japan-wide ID: `(0x115 + N//32) << 8 \| (N%32)`) | `32×28px` 4-color indexed blue shield with centered `6×9` bold white digits (e.g., Route 158 = `0x1191e`). All 459 Japan national routes (1–507) are pre-baked into the shared TYP (`539 KB` total) so installing multiple `.img` files simultaneously never causes TYP conflicts |

---

## 4. Empirical Findings on Garmin Fenix 8 (51mm AMOLED)

Every watch-specific quirk below was measured directly on real Fenix 8 hardware (DUT) to prevent regressions when customizing or porting:

| Topic | Observed Fenix 8 Behavior | Solution Implemented |
|---|---|---|
| **Line-Width Scaling & 2:1 Contours** | Native vector lines (`LineWidth`/`BorderWidth`) render at **~2.0×** physical AMOLED pixels, whereas bitmap XPM lines (`32×H`) render at **1.0×** physical pixels | Scale `solid_open` bridge and `tunnel` XPM heights by **2×** for exact 1px width parity with ground roads (widening bridge parapets by `+2px` per side per `std3.json` `ftCode=2703`). Furthermore, exploit this 2:1 ratio for contours & depth contours: **50m index (`0x22`/`0x25`) = native `LineWidth=1` (2px physical, `#B48424`)** vs **10m intermediate (`0x21`/`0x24`) = `solid_1px` `32×1` XPM (1px physical, `#C8A03C`)**, matching GSI's official `1.4px : 0.7px` 2:1 hierarchy cleanly even on steep Alpine cliffs |
| **Micro-Dot Scaling & Dense Dedup** | Upscaling micro-dot sprites (gravel `3×3px`, vegetation boundary `4×4px`, erosion/depth `8×8px`) to standard `15px` icons creates giant dots across riverbeds. Additionally, gravel dots (`ftCode=7601`) are spaced 5–15m apart, so a ~28m dedup grid drops 40–50% of valid dots | Preserve native 1:1 dimensions for `max(w, h) <= 8` sprites (`FontStyle=NoLabel`, `resolution 24`), and tighten `landformp`/`symbol` tile-seam dedup to **`~2.2m` (`* 50000`)**, eliminating `<0.5m` MVT tile-buffer duplicates while preserving 100% of gravel/scree dots |
| **Official GSI Patterns & `UseOrientation=Y` Axis** | Garmin TYP hard-caps line XPM horizontal period at **32px**. On Fenix 8, `UseOrientation=Y` maps XPM **`row 0` to the RIGHT** of polyline direction and **`row H-1` to the LEFT**; an off-center solid stroke leaves outer gaps at 90° corners | `road_garden` (`32×6` parallel dashed rails), `road_trail` (`32×2` 12:4 dashes), wetland (`13:3` vertically aligned dashes), weir (`32×13` XPM centering its 3px solid line on `row 5..7` with right-side dashes on `row 0..1` for gap-free 90° corners), JR double-track (`32×6` `[11:10:1:10]`), and private rail (`32px` single tick) |
| **GSI Width Code `rnkWidth=5` (<3m / Unknown)** | In GSI Vector data, both `rnkWidth=0` and `5` mean "<3m / other / unknown" (`1` = 3–5.5m, `3`/`4` = ≥13m); treating `5` as wide promotes narrow alleys to double-line roads | Strictly map `rnk in (0, 5)` to `road_alley` (`0x10610`, single gray line `#9E9E9E`) and only `rnk in (3, 4)` to wide tiers |
| **Bridge Endpoint Caps ("L-Notches")** | Standard `LineWidth+BorderWidth` closes both ends of separate `lv1`/`lv2` bridge segments with axis-aligned border caps | Use borderless-end `solid_open` XPM for `*_br`, `*_lv2`, and `rail_station` |
| **Standard Polyline Limit** | Standard types `0x38+` and certain standard XPMs (`0x14`/`0x35`) may be silently skipped by Fenix 8 | Assign road tunnels to proven Extended types `0x10615..0x10618` inside `lv_base` (`draw-priority=26`) beneath ground roads |
| **Same-Layer Extended Z-Order** | Within one layer, extended polylines are not globally ordered across subdivisions, allowing white local streets to overlap red/yellow arterials | Separate ground arterials & railways into dedicated `lv0_major` (`draw-priority=29`) above `lv0` (`28`) |
| **Cross-`.img` Extended Type Collisions** | Repurposing an existing Extended Type ID across co-installed `.img` files causes color/style corruption | Freeze all existing `FID=7781`/`7782` Type IDs; allocate new features only in unused blocks (e.g., `0x11501..0x12f1f`) |
| **Shared-`FID` Multi-`.img` TYP Selection** | When multiple `.img` files share `FID=7781` (or `7782`), Fenix 8 loads only ONE representative `.TYP` file; per-sheet route definitions cause missing shields (green circles) on other sheets | Pre-bake **all 459 Japan national routes (1–507)** as compact 4-color 2-bit XPMs into every `.img`'s shared TYP (`539 KB`), and assign distinct 8.3 TYP names (`GSI_STD_.TYP` vs `GSI_EN__.TYP`) |
| **Latin Lowercasing under UTF-8** | `--code-page=65001` forces ASCII/fullwidth Latin letters after Japanese text into lowercase (`ＰＡ` → `ｐａ`) | Use **`--code-page=932` (Shift_JIS, without `--lower-case`)** for JA and **`--code-page=1252`** for EN |
| **Sprite POI Label Suppression** | Multi-color sprite POIs (`0x110xx..0x113xx`) suppress map text on Fenix 8; only `1×1` transparent POIs (`0x1140x`) reliably show text | Emit paired east-offset transparent label POIs (`0x11407`) for elevation spots, triangulation points, and benchmarks (`• 1505`, `△ 3190.0`) |
| **POI Label Font Color** | Fenix 8 ignores `[_point]` `DayCustomColor` and renders POI text in black | Accepted as firmware limitation (TYP retains `std3.json` colors for viewers and future firmware) |
| **Index Contour Elevation Units** | Garmin `0x22` interprets raw elevation values as feet (`50` displays as `15 M`) | Convert meters to feet in `mkgmap` style via `${gsi_ele\|conv:m=>ft}` so `50 M` renders accurately |
| **RAM Cache / MTP File Replacement** | Overwriting an `.img` via MTP without rebooting can leave stale tile/TYP fragments in Fenix 8 RAM | Provide `--preview` (`_p01.._pff`, dedicated `FID=7801..8055`) for dev testing, and document rebooting the watch after MTP updates |
| **255-Line Subdivision Cap & `--allow-reverse-merge`** | `mkgmap`'s `MapSplitter` enforces `MAX_NUM_LINES=255` on standard lines only. Enabling `--allow-reverse-merge` on `lv1`/`lv2` folds MVT buffer bridge duplicates 180° into closed caps, and on `lv_base` flips directional XPMs; omitting it on ground roads leaves T-junction gaps | Apply `--allow-reverse-merge` strictly to symmetric ground road layers (`lv0_casing` / `lv0` / `lv0_major`), omitting it on `lv_base` and `lv1`/`lv2` |
| **Sharp Curve V-Nicks on XPM Bridges** | `solid_open` XPM lines render flat-ended segments without round vertex joins, leaving tiny outer V-nicks on tight 20–30° IC spiral ramps | Apply Chaikin / quadratic-Bezier smoothing on bends ≥14° in `lv1`/`lv2` and extend lower-layer handoffs ~6m underneath upper-layer curves |

---

## 5. Sheet Catalog IDs & Output Filenames

`data/zukaku_japan.json` (130 regions / 4,434 official 1:25,000 sheets) assigns two identifiers per sheet:

- **Internal Catalog ID (`id`)**: `<region_code>_<col:02d>_<row:02d>` (e.g., `r061_07_02` = Region 61 *Takayama*, grid `7-2` *Kamikochi*, matching `code` in `data/regions_japan.json`).
- **Output Filename (`img_filename`)**: `<region_romaji>_<col:02d>_<row:02d>_<sheet_romaji>.img` (e.g., `takayama_07_02_kamikouchi.img`, or `_en.img` for English edition — 100% unique ASCII names generated by `compiler/naming.py`).

The CLI (`compiler/img_builder.py`) accepts Japanese names (`上高地`), official grid codes (`高山:7-2`), Romaji names (`takayama_07_02_kamikouchi` / `kamikouchi`), or internal IDs (`r061_07_02`).

---

## 6. Official Specifications & References

- GSI Vector Map Experiment Repository: https://github.com/gsi-cyberjapan/gsimaps-vector-experiment
- Standard Map Style (`std3.json`): https://maps.gsi.go.jp/vector/data/std3.json
- Feature Codes & Zoom Levels (`dataspec.pdf`): https://maps.gsi.go.jp/help/pdf/vector/dataspec.pdf
- Feature Attributes (`attribute.pdf`): https://maps.gsi.go.jp/help/pdf/vector/attribute.pdf
- GSI 1:25,000 Map Sheet Lat/Lon Index: https://www.gsi.go.jp/chizuhensyu/zukaku_ido_keido1.html
- GSI Rules on English Notation of Geographical Names (amended March 2026): https://www.gsi.go.jp/kihonjohochousa/multilingual.html
- `mkgmap` Documentation: https://www.mkgmap.org.uk/doc/index.html
- Garmin `.img` Subfiles Format Specification (Herbert Oppmann, 2023): https://www.memotech.franken.de/FileFormats/Garmin_IMG_Subfiles_Format.pdf
