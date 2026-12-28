# Souls FXR Studio

Открытая студия (Desktop / Web / CLI) для работы с эффектами **FXR** игр FromSoftware: чистый Python-транслятор **Bloodborne FXR2 → Dark Souls III FXR3**, **3D-превьюер шейдеров**, **Dashboard** (Recolor / Scale / Rate of Time / Replace Resources), **2D-граф узлов**, **lossless FXR JSON редактор** и **WebSocket live-reload**.

> Бинарная карта полей и формулы шейдеров основаны на открытом атласе [bloodborne-ds3-fxr-atlas](https://github.com/mrSYMB/bloodborne-ds3-fxr-atlas) (`fxr_schema.json` встроен).

## Основные возможности

- **Чистый бинарный кодек FXR3 (`Version = 4` DS3 / `Version = 5` Sekiro):** чтение, валидация и сборка `.fxr` в памяти без внешних `.exe` и без ванильных XML-шаблонов.
- **Автоматический транслятор Bloodborne FXR2 → DS3 FXR3:** перенос эмиттеров, физики, кубических сплайнов Эрмита (`cls 149 → TypeEnumA=80`), BlendMode `0..7`, билбордов (`A603/A604`), моделей (`A605`), лент (`A606`), искажений (`A607`), Point Light (`A609`) и GPU-частиц (`A10000/A10003`).
- **Нативное окно Windows (`WebView2` / `pywebview`) и режим браузера (`--web`):** поддержка Drag-and-Drop для любых `.fxr` (автоопределение FXR2/FXR3) и встроенный `Demo FXR3` для запуска без файлов игры.
- **3D-превьюер на Three.js, Dashboard, 2D Structure View, Lossless JSON/XML и CLI.**

## Быстрый старт

```bash
pip install -r requirements.txt
python -m souls_fxr_studio
```

Режим браузера: `python -m souls_fxr_studio --web --port 8768`.  
CLI-справка: `python -m souls_fxr_studio convert --help`.

## Лицензия

MIT ([LICENSE](LICENSE)).
