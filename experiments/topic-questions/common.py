"""Paths and loaders shared by the scripts of this folder."""

import ast
import json
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# The prompts, the sampling and the rules in use are imported from the pipeline itself, never copied.
sys.path[:0] = [str(ROOT / "apps/processor/src"), str(ROOT / "packages/contracts/src")]
PROD, BENCHMARK = "overhaul3-prod", "overhaul3-regroup"


def read_json(path):
    """Read one JSON file."""

    return json.loads(pathlib.Path(path).read_text())


def write_json(path, value):
    """Write JSON with one top-level list entry per line, so a diff stays readable."""

    if isinstance(value, dict) and all(isinstance(rows, list) for rows in value.values()):
        blocks = [f'"{key}": [\n' + ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n]" for key, rows in value.items()]
        text = "{\n" + ",\n".join(blocks) + "\n}\n"
    else:
        text = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
    pathlib.Path(path).write_text(text)


def decision_models():
    """Load `experiments/decision-models/run_models.py` without running it.

    That script calls `main()` when imported, so its last statement is dropped before it is executed.

    Returns:
        Module with `post`, `criteria`, `MATTER_RULE` and the other names of the script.
    """

    path = ROOT / "experiments/decision-models/run_models.py"
    tree = ast.parse(path.read_text())
    last = tree.body[-1]
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call) and getattr(last.value.func, "id", "") == "main":
        tree.body.pop()
    module = types.ModuleType("decision_models")
    exec(compile(tree, str(path), "exec"), module.__dict__)
    return module


def provisional_name(text, topic_id):
    """Name a topic nobody described yet with the pipeline's own function.

    `steps/match_topics.py` imports MongoDB packages this machine does not have, so only the function is taken from it.

    Args:
        text: Text of the topic's most central post.
        topic_id: Topic ID, the fallback name.
    """

    from trend_processor.processing.cluster_judge import clip_text

    path = ROOT / "apps/processor/src/trend_processor/steps/match_topics.py"
    wanted = [node for node in ast.parse(path.read_text()).body
              if getattr(node, "name", "") == "provisional_name" or (isinstance(node, ast.Assign) and node.targets[0].id == "NAME_MAX_CHARS")]
    names = {"clip_text": clip_text}
    exec(compile(ast.Module(wanted, []), str(path), "exec"), names)
    return names["provisional_name"]({"analysis_text": text}, topic_id)
