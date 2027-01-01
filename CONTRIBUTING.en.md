# Customization & Development Guide (`gsi-garmin-map`)

> 🇯🇵 **[日本語](CONTRIBUTING.md)** | 🇺🇸 **English**

Because this is a personal hobby project, I generally do not actively triage, review, or merge external Issues or Pull Requests.
Please use this guide as **developer notes when forking, customizing, or extending this tool freely under the MIT License**.

---

## Development Setup

```bash
git clone https://github.com/my-devpj/gsi-garmin-map.git
cd gsi-garmin-map
python tools/setup_mkgmap.py     # Downloads mkgmap into vendor/mkgmap/ (Java 17+ required)
python tests/verify_skeleton.py  # Unit & classifier regression tests
```

If `mkgmap.jar` is located elsewhere, you can point to it via the environment variable `MKGMAP_JAR=/path/to/mkgmap.jar`.

---

## Style & TYP Tuning Workflow (Important)

Garmin watches (especially Fenix 8) aggressively cache `.typ` definitions per `FAMILY_ID`. **When modifying Type IDs or XPM bitmaps for real-hardware testing, either use `--preview` or reboot the watch after transferring the updated `.img`**:

```bash
# 1. Run regression tests & verify mkgmap style syntax (maintain 0 warnings)
python tests/verify_skeleton.py
java -jar vendor/mkgmap/mkgmap-*/mkgmap.jar --style-file=work/test_style --check-styles

# 2. Build a Preview edition (auto-assigns _p01.._pff & isolated FID 7801..8055)
python -m compiler.img_builder 上高地 --preview
python -m compiler.img_builder 上高地 --lang en --preview

# 3. Inspect binary .img internals (6-layer draw-priority / transparent / code page)
python tests/inspect_img.py output/img/takayama_07_02_kamikouchi_p01.img
```

In the browser UI (`python server/server.py` or `python server/server.py --en`), opening `http://127.0.0.1:8766/?dev=1` reveals a Preview mode toggle in the header.

---

## Architecture Notes for Customizers

1. **Keep Zero External Python Dependencies**: Everything runs strictly on the Python 3 standard library so Windows 11, macOS, and Linux users never need `pip install`.
2. **Single Source of Truth**: All Garmin Type IDs, `mkgmap` rules, and TYP definitions are generated from `compiler/type_registry.py` (direct edits inside `work/style/` or generated `.txt` files will be overwritten).
3. **Read the Hardware Findings First**: Empirically verified Fenix 8 quirks (6-layer 2-pass `draw-priority`, `solid_open` 2× XPM scaling, 2:1 `LineWidth=1` vs `32×1` XPM contours, `UseOrientation=Y` axis orientation, `CodePage=932`/`1252`, universal 459-route TYP, frozen Type IDs, standard `0x38+` drop behavior) are documented in [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md) (Japanese: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).
4. **Respect GSI Tile Servers & Attribution**: Preserve local PBF tile caching & rate limiting (`mvt_decoder.py`) as well as the required GSI attribution (`Source: Geospatial Information Authority of Japan (GSI Vector Map experimental tiles, processed)`).
5. **Real-Hardware Refresh Tip**: Whenever replacing an existing `.img` of the same sheet via USB MTP, power off and reboot the watch once after disconnecting USB to flush cached map tiles cleanly.
