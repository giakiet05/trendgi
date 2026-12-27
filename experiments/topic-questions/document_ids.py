"""Print the ID of every document the chosen cases need, as one JSON line for `export_texts.py`."""

import json

import common


def main():
    """Print the sorted IDs."""

    cases, topics = common.read_json(common.HERE / "cases.json"), common.read_json(common.HERE / "topics.json")["topics"]
    ids = {document for topic in topics for document in (*topic["anchors"], *topic["first_posts"])}
    for kind in ("clusters", "births", "topics"):
        ids |= {document for case in cases[kind] for document in case["posts"]}
    ids |= {document for kind in ("pairs", "births") for case in cases[kind] for side in case["posts" if kind == "pairs" else "pair_posts"] for document in side}
    print(json.dumps(sorted(ids)))


if __name__ == "__main__":
    main()
