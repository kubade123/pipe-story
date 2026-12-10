"""Entry point for the PyInstaller one-folder build (pipestory.exe + pipeline\; tools/ci/pyinstaller.ps1)."""
from pipestory.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
