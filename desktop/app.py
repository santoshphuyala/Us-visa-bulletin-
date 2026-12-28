"""Desktop wrapper for the single-file US Visa Bulletin Tracker web app."""

from pathlib import Path
import sys
import webview


def get_index_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "index.html"


def main() -> None:
    index_path = get_index_path()
    if not index_path.is_file():
        raise FileNotFoundError(f"Could not find bundled index.html at: {index_path}")

    webview.create_window(
        "US Visa Bulletin Tracker",
        index_path.as_uri(),
        width=1280,
        height=840,
        min_size=(800, 600),
    )
    webview.start()


if __name__ == "__main__":
    main()
