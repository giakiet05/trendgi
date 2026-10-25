"""Expose the one-poll CLI through python -m youtube_scraper."""

from youtube_scraper.main import main


if __name__ == "__main__":
    raise SystemExit(main())
