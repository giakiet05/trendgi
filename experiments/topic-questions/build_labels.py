"""Copy the 66k benchmark's own story labels for the posts the chosen cases read. Writes `labels/benchmark.json`.

Usage: python3 build_labels.py <dump dir>
"""

import collections
import json
import pathlib
import sys

import common

LABELS = common.ROOT / "experiments/ground-truth/sets/benchmark-66k-v2/labels.jsonl"
# Topics of `overhaul3-regroup` whose matter is a labelled story. The other topics have no label and are not scored.
STORIES = {
    "Pháp xảy ra bạo loạn": "france_unrest", "BIGBANG tổ chức concert tại Hà Nội": "bigbang", "Cục Trẻ em lấy ý kiến hiến tạng": "organ_donation",
    "Apple ra mắt iPhone Duo": "iphone_duo", "Quán Nhà Haha ra mắt": "quan_nha_haha", "California Fitness & Yoga đóng cửa hàng loạt": "california_fitness",
    "Halloween 2026 tại Việt Nam": "halloween", "Đường lên đỉnh Olympia 2026": "olympia", "Mr Pips lừa đảo": "shark_binh_trial",
    "Binance bị hack": "binance_hack", "Bầu cử giữa kỳ Mỹ": "us_midterms", "Phạm nhân trốn Trại giam A2": "a2_prison_escape", "ECCO Việt Nam giải thể": "ecco",
}


def main():
    """Write the story of every topic and of every post, and print what is covered."""

    dump = common.read_json(pathlib.Path(sys.argv[1]) / f"{common.BENCHMARK}.json")
    content = dict(dump["documents"])
    labels = {row["content_item_id"]: row["label"] for row in map(json.loads, LABELS.read_text().splitlines())}
    cases = common.read_json(common.HERE / "cases.json")
    posts = {document for kind in ("clusters", "topics") for case in cases[kind] if case["series"] == common.BENCHMARK for document in case["posts"]}
    topics = {topic["id"]: STORIES[topic["name"]] for topic in dump["topics"] if topic["name"] in STORIES}
    # A post missing from the label file was never labelled; it stays null and counts as unclear.
    common.write_json(common.HERE / "labels/benchmark.json", {"topics": topics, "posts": {document: labels.get(content[document]) for document in sorted(posts)}})
    print(len(topics), "topics,", collections.Counter(labels.get(content[document]) for document in posts).most_common())


if __name__ == "__main__":
    main()
