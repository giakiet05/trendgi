"""The proposed first-writing prompt: the running prompt plus two ideas, written as three replacements.

Run as a script with the exported set to print the diff: python3 prompt.py <set.json>
"""

import difflib
import json
import pathlib
import sys

# (running text, proposed text); the running text must occur exactly once in the running prompt.
EDITS = (
    ("dùng tên đầy đủ, chính thức.\n",
     "dùng tên đầy đủ, chính thức. Chỉ ghi tên, không kèm chức vụ, danh hiệu hay địa chỉ hành chính, trừ khi thiếu thì "
     "không biết là ai.\n"),
    ("  * Viết trung tính và bền: vẫn phải đúng khi chuyện có diễn biến mới.\n",
     "  * Viết trung tính và bền: vẫn phải đúng khi chuyện có diễn biến mới.\n"
     "  * Viết theo cả chuyện, không theo diễn biến mới nhất.\n"),
    ("  * Không thu hẹp theo một địa điểm hay khía cạnh phụ nếu các bài trải rộng hơn.\n",
     "  * Đặt theo cả chuyện, không theo diễn biến mới nhất: \"Đội A dự giải B\", không phải \"Đội A thắng trận mở màn "
     "giải B\".\n"
     "  * Không thu hẹp theo một địa điểm hay khía cạnh phụ nếu các bài trải rộng hơn.\n"),
)


def revise(instructions):
    """Return the proposed prompt.

    Args:
        instructions: Running first-writing prompt.

    Raises:
        ValueError: A replaced passage is missing or repeated, so the prompt is not the one this was written for.
    """

    for old, new in EDITS:
        if instructions.count(old) != 1:
            raise ValueError(f"passage must occur exactly once: {old!r}")
        instructions = instructions.replace(old, new)
    return instructions


def main():
    """Print the unified diff between the running and the proposed prompt."""

    running = json.loads(pathlib.Path(sys.argv[1]).read_text())["instructions"]
    sys.stdout.writelines(difflib.unified_diff(running.splitlines(True), revise(running).splitlines(True), "running", "proposed", n=1))


if __name__ == "__main__":
    main()
