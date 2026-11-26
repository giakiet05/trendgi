"""Allow `python -m facebook_scraper` to run one CLI poll."""

from facebook_scraper.main import main

if __name__ == "__main__":
    raise SystemExit(main())
