"""PyInstaller entrypoint wrapper for Souls FXR Studio."""

from souls_fxr_studio.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
