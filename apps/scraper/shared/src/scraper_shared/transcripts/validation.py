"""Re-export the shared transcript validator so existing scraper imports keep working."""

from trend_contracts.validation import validate_transcript

__all__ = ["validate_transcript"]
