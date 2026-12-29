# Souls FXR Studio

[English](README.md) | **Русский**

Открытая студия (Desktop / Web / CLI) для работы с эффектами **FXR** игр FromSoftware: чистый Python-транслятор **Bloodborne FXR2 → Dark Souls III FXR3**, **3D-превьюер шейдеров**, **Dashboard** (Recolor / Scale / Rate of Time / Replace Resources), **2D-граф узлов**, **lossless FXR JSON редактор** и **WebSocket live-reload**.

> Бинарная карта полей и формулы шейдеров основаны на открытом атласе [bloodborne-ds3-fxr-atlas](https://github.com/mrSYMB/bloodborne-ds3-fxr-atlas) (`fxr_schema.json` встроен).

## Скриншоты

### Dashboard и Dual 3D-превью (сфера лута)
![Dashboard и Dual 3D-превью](docs/screenshots/01_dashboard.png)

### 2D Structure View (граф узлов)
![2D Structure View](docs/screenshots/02_structure_graph.png)

### Инспектор слоя и Atlas Spec (сфера лута)
![Инспектор слоя и Atlas Spec](docs/screenshots/03_layer_inspector.png)

### Камин — многослойный огонь и GPU-искры (`A10000`)
![Камин Dual 3D Preview](docs/screenshots/04_fireplace_dual3d.png)

### Дымка купальни — ориентированный box-эмиттер и BlendMode 6
![Дымка купальни Dual 3D Preview](docs/screenshots/05_bath_mist_dual3d.png)

### Свеча — одиночный постоянный язычок `A59 → A603`
![Свеча Dual 3D Preview](docs/screenshots/06_candle_flame_dual3d.png)

## Основные возможности

- **Чистый бинарный кодек FXR3 (`Version = 4` DS3 / `Version = 5` Sekiro):** чтение, валидация и сборка `.fxr` в памяти без внешних `.exe` и без ванильных XML-шаблонов.
- **Автоматический транслятор Bloodborne FXR2 → DS3 FXR3:** перенос эмиттеров (`A28/30/31/32/4/8/10/18/117 → A400..404`, `E37:2034 → A301`), физики, кубических сплайнов Эрмита (`cls 149 → TypeEnumA=80`), BlendMode `0..7`, билбордов (`A71/59/27/20 → A603`), линий/искр (`A66 → A602`), мультитекстур (`A604`), моделей (`A61/108 вкл. компактный 41-arg → A605`), лент (`A606`), искажений (`A607`), Point Light (`A609`) и GPU-частиц (`A10000/A10003`).
- **Нативное окно Windows (`WebView2` / `pywebview`) и режим браузера (`--web`):** поддержка Drag-and-Drop для любых `.fxr` (автоопределение FXR2/FXR3) и встроенный `Demo FXR3` для запуска без файлов игры.
- **3D-превьюер на Three.js, Dashboard, 2D Structure View, Lossless JSON/XML и CLI.**

## Скачать портативный `.exe` для Windows

Установка Python не требуется — скачайте `SoulsFXRStudio-v1.1.0-win64.zip` из [GitHub Releases](https://github.com/mrSYMB/souls-fxr-studio/releases/latest), распакуйте и запустите **`SoulsFXRStudio.exe`** (работает через встроенный Windows Edge WebView2).

## Область применения и ограничения (v1.1.0)

- Работает с **уже распакованными `.fxr` файлами** (архивы `.ffxbnd.dcx` и `.tpf` напрямую не открывает — для распаковки используйте WitchyBND / Smithbox).
- Без параметра **`--textures <png_dir>`** (папка с распакованными `.png` спрайтами) 3D-превью рисует процедурный радиальный глоу-спрайт вместо оригинального узора текстуры.
- Поддерживаются **Bloodborne FXR2** и **Dark Souls III / Sekiro FXR3** (`Version 4 / 5`); расширения Elden Ring и Armored Core VI пока не реализованы.
- Проверено на **полном корпусе Bloodborne FXR2 (10,540 файлов)**: **10,527 / 10,527 (100.00%)** валидных FXR2 транслируются, компилируются и проходят валидацию с **0 ошибок** и **0 нарушений `EB=1004`** (пропущены 13 нестандартных stub-корней).

## Быстрый старт (из исходников)

```bash
pip install -r requirements.txt
python -m souls_fxr_studio
```

Режим браузера: `python -m souls_fxr_studio --web --port 8768`.  
CLI-справка: `python -m souls_fxr_studio convert --help`.

## Лицензия

MIT ([LICENSE](LICENSE)).
