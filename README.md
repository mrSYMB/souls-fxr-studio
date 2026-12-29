# Souls FXR Studio

**English** | [Русский](README_RU.md)

Open-source desktop, web, and CLI studio for FromSoftware **FXR** visual effect files — featuring a pure-Python **Bloodborne FXR2 (64-bit FXR1) → Dark Souls III FXR3** binary translator, **3D shader preview**, **Dashboard** (Recolor / Scale / Rate of Time / Replace Resources), **2D node graph**, **lossless FXR JSON editor**, and **WebSocket live reload**.

> Binary field mappings and shader formulas are backed by the open [bloodborne-ds3-fxr-atlas](https://github.com/mrSYMB/bloodborne-ds3-fxr-atlas) specification (`fxr_schema.json` bundled).

## Screenshots

### Dashboard & Dual 3D Preview (Loot Orb)
![Dashboard & Dual 3D Preview](docs/screenshots/01_dashboard.png)

### 2D Structure View
![2D Structure View](docs/screenshots/02_structure_graph.png)

### Layer Inspector & Atlas Spec (Loot Orb)
![Layer Inspector & Atlas Spec](docs/screenshots/03_layer_inspector.png)

### Fireplace — Multi-layer Flames & GPU Embers (`A10000`)
![Fireplace Dual 3D Preview](docs/screenshots/04_fireplace_dual3d.png)

### Bath Mist — Oriented Box Emitter & BlendMode 6
![Bath Mist Dual 3D Preview](docs/screenshots/05_bath_mist_dual3d.png)

### Candle Flame — Single Persistent `A59 → A603`
![Candle Flame Dual 3D Preview](docs/screenshots/06_candle_flame_dual3d.png)

## Key Features

- **Pure-Python FXR3 Binary Codec (`Version = 4` DS3 / `Version = 5` Sekiro):** Reads, validates, and writes `.fxr` binaries directly in memory (~1–10 ms) with zero external `.exe` compilers and zero copyrighted XML templates.
- **Automatic Bloodborne FXR2 → DS3 FXR3 Translator:** Translates emitters (`A28/30/31/32/4/8/10/18/117 → A400..404`, `E37:2034 → A301`), movement (`A55/60/64/83/84/105/106`), cubic Hermite splines (`cls 149 → TypeEnumA=80`), BlendModes (`0..7`), Billboards (`A71/59/27/20 → A603`), Multi-Texture (`A70 → A604`), Lines/Streaks (`A66 → A602`), Models (`A61/108 incl. compact 41-arg → A605`), Ribbons (`A40 → A606`), Distortion (`A43 → A607`), Point Lights (`A24 → A609`), and GPU particles (`A10000/A10003`).
- **Native Windows Desktop App (`WebView2` / `pywebview`) & Browser Mode (`--web`):** Drag-and-drop any `.fxr` file (auto-detects FXR2 vs FXR3) or explore the built-in Demo FXR3 with zero game files required.
- **Dual 3D Three.js Viewport:** Real-time preview using reverse-engineered BB (`tex.rgb² · v0`) and DS3 (`texEff² · normalize(v0)² · length(v0)`) shader math, all 8 blend modes, cubic Hermite evaluation, emitters, gravity, and Point Light visualization.
- **Dashboard Global Operations:**
  - **Global Recolor** (`Replace Hue`, `Shift HSV`, `Tint RGB` — preserves HDR headroom, curves, bloom, and lights)
  - **Global Scale** (quads, models, curves, positions, emitters, speeds, lights)
  - **Rate of Time** (lifetimes, durations, intervals, curve timestamps, linear speeds, quadratic gravity)
  - **Replace Resources** (texture / model / sound / sub-FXR table with JSON map export/import)
- **2D Structure View:** Interactive pan/zoom Canvas tree (`Root → EA → EB → Actions`) with ActionID search and click-to-inspect.
- **Lossless FXR JSON & Raw XML Editor + WebSocket Live Reload:** Compatible with [fxr-ws-reloader](https://github.com/EvenTorset/fxr-ws-reloader) (`ws://127.0.0.1:24621`).

## Download Portable Windows `.exe`

No Python installation required — grab `SoulsFXRStudio-v1.1.0-win64.zip` from [GitHub Releases](https://github.com/mrSYMB/souls-fxr-studio/releases/latest), extract it anywhere, and run **`SoulsFXRStudio.exe`** (uses Windows Edge WebView2).

## Scope & Current Limitations (v1.1.0)

- Works with **unpacked `.fxr` files** (does not directly unpack `.ffxbnd.dcx` or `.tpf` archives — use WitchyBND / Smithbox for archive extraction).
- 3D viewport uses a procedural radial glow sprite unless you pass **`--textures <png_dir>`** pointing to extracted `.png` textures (`s00123.png` / `123.png`).
- Targets **Bloodborne FXR2** (64-bit FXR1) and **Dark Souls III / Sekiro FXR3** (`Version 4 / 5`). Elden Ring and Armored Core VI FXR3 extensions are not covered yet.
- Verified across the **entire Bloodborne FXR2 corpus (10,540 files)**: **10,527 / 10,527 (100.00%)** valid FXR2 files translate, compile, and validate with **0 errors** and **0 `EB=1004` slot violations** (13 stub/non-standard roots skipped).

## Installation (From Source)

```bash
git clone https://github.com/mrSYMB/souls-fxr-studio.git
cd souls-fxr-studio
pip install -r requirements.txt
```

## Usage

### Desktop App (Windows WebView2)
```bash
python -m souls_fxr_studio
# Optional: preload a folder of .fxr files and extracted .png textures
python -m souls_fxr_studio --dir path/to/fxr --textures path/to/pngs
```
Or double-click `launch_studio.bat` on Windows.

### Browser Server Mode
```bash
python -m souls_fxr_studio --web --port 8768
```

### Standalone CLI
```bash
# Translate Bloodborne FXR2 -> DS3 FXR3
python -m souls_fxr_studio convert bb_f000900201.fxr out_f000921460.fxr --id 921460

# Inspect structure, resources, and color palette
python -m souls_fxr_studio inspect effect.fxr

# Global Recolor / Scale / Retime / Replace Resources
python -m souls_fxr_studio recolor effect.fxr out.fxr --mode replace --color "#00ccff" --val 1.2
python -m souls_fxr_studio scale effect.fxr out.fxr --factor 1.5
python -m souls_fxr_studio retime effect.fxr out.fxr --rate 2.0
python -m souls_fxr_studio replace-resources effect.fxr out.fxr --type texture --old-id 505 --new-id 9999

# Lossless FXR3 <-> JSON round-trip
python -m souls_fxr_studio to-json effect.fxr effect.json
python -m souls_fxr_studio from-json effect.json rebuilt.fxr
```

## License

MIT License — see [LICENSE](LICENSE).
