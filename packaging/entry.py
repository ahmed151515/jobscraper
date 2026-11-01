"""PyInstaller entry point (absolute import works in a frozen bundle)."""

from jobscraper.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
