"""Source share cap applied by SELECT_DOCUMENTS (ADR-0045)."""

from __future__ import annotations

import unittest
from collections import Counter
from dataclasses import dataclass

from trend_processor.processing.source_balance import cap_source_share, source_limits


@dataclass(frozen=True)
class Doc:
    """Minimal selected document."""

    source: str
    content_item_id: str


def docs(**counts: int) -> list[Doc]:
    """Build documents with distinct item IDs per source, interleaved like an ID-ordered selection."""

    built = [Doc(source, f"{source}-{index}") for source, count in counts.items() for index in range(count)]
    return sorted(built, key=lambda doc: doc.content_item_id[::-1])


class SourceLimitsTest(unittest.TestCase):
    """Limits keep every source within the share of the kept total."""

    def test_dominant_source_is_cut_to_the_share(self) -> None:
        limits = source_limits(Counter(news=600, youtube=200, threads=150, tiktok=50), 0.35)
        self.assertEqual(limits["youtube"], 200)
        self.assertEqual(limits["news"], 215)  # floor(0.35 * 400 / 0.65)
        self.assertLessEqual(limits["news"] / sum(limits.values()), 0.35)

    def test_sources_within_the_share_are_untouched(self) -> None:
        counts = Counter(news=30, youtube=30, threads=40)
        self.assertEqual(source_limits(counts, 0.4), dict(counts))

    def test_second_source_pushed_over_by_the_first_cut_is_cut_too(self) -> None:
        limits = source_limits(Counter(news=1000, youtube=420, threads=100), 0.4)
        total = sum(limits.values())
        self.assertTrue(all(count <= 0.4 * total + 1e-9 for count in limits.values()), limits)
        self.assertEqual(limits["threads"], 100)

    def test_a_lone_source_is_never_capped(self) -> None:
        self.assertEqual(source_limits(Counter(news=500), 0.3), {"news": 500})

    def test_share_of_one_keeps_everything(self) -> None:
        counts = Counter(news=900, tiktok=1)
        self.assertEqual(source_limits(counts, 1.0), dict(counts))

    def test_share_below_one_over_sources_levels_instead_of_emptying(self) -> None:
        # Two sources cannot both stay under 40%: cutting one must not spiral every source to zero.
        self.assertEqual(source_limits(Counter(news=600, youtube=300), 0.4), {"news": 300, "youtube": 300})

    def test_limits_hold_the_share_for_many_shapes(self) -> None:
        shapes = [Counter(news=8623, youtube=3185, facebook=1876, threads=762, tiktok=148),
                  Counter(news=5, youtube=5, threads=5, tiktok=5, facebook=80), Counter(a=3, b=2, c=1)]
        for counts in shapes:
            for share in (0.25, 0.35, 0.5, 0.9):
                limits = source_limits(counts, share)
                effective = max(share, 1 / len(counts))
                total = sum(limits.values())
                self.assertTrue(all(0 < limits[s] <= counts[s] for s in counts), (counts, share, limits))
                self.assertTrue(all(count <= effective * total + 1 for count in limits.values()), (counts, share, limits))

    def test_invalid_share_is_rejected(self) -> None:
        for share in (0, -0.1, 1.5):
            with self.assertRaises(ValueError):
                source_limits(Counter(news=1, tiktok=1), share)


class CapSourceShareTest(unittest.TestCase):
    """Dropped documents are chosen by a stable per-item hash."""

    def test_none_keeps_every_document(self) -> None:
        selected = docs(news=50, tiktok=5)
        kept, dropped = cap_source_share(selected, None, salt="42")
        self.assertEqual(kept, selected)
        self.assertEqual(dropped, {})

    def test_cap_drops_only_the_dominant_source_and_keeps_order(self) -> None:
        selected = docs(news=600, youtube=200, threads=150, tiktok=50)
        kept, dropped = cap_source_share(selected, 0.35, salt="42")
        self.assertEqual(dropped, {"news": 385})
        self.assertEqual(Counter(doc.source for doc in kept), Counter(news=215, youtube=200, threads=150, tiktok=50))
        positions = {doc: index for index, doc in enumerate(selected)}
        self.assertEqual([positions[doc] for doc in kept], sorted(positions[doc] for doc in kept))

    def test_kept_items_stay_kept_when_the_window_slides(self) -> None:
        before = docs(news=600, youtube=300)
        # Next run: the 100 oldest news items leave the window, 100 new ones arrive, other sources unchanged.
        after = [doc for doc in before if not (doc.source == "news" and int(doc.content_item_id.split("-")[1]) < 100)]
        after += [Doc("news", f"news-{index}") for index in range(600, 700)]
        kept_before, _ = cap_source_share(before, 0.4, salt="42")
        kept_after, _ = cap_source_share(after, 0.4, salt="42")
        surviving = {doc.content_item_id for doc in kept_before} & {doc.content_item_id for doc in after}
        kept_now = {doc.content_item_id for doc in kept_after}
        # Same limit, same hash order: nearly every item kept before and still in the window is kept again.
        self.assertGreater(len(surviving & kept_now) / len(surviving), 0.75)

    def test_salt_changes_the_sample_but_not_the_counts(self) -> None:
        selected = docs(news=400, tiktok=100)
        first, _ = cap_source_share(selected, 0.5, salt="42")
        second, _ = cap_source_share(selected, 0.5, salt="43")
        self.assertEqual(len(first), len(second))
        self.assertNotEqual({doc.content_item_id for doc in first}, {doc.content_item_id for doc in second})


if __name__ == "__main__":
    unittest.main()
