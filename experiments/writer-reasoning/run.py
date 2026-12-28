"""Write part summaries or topic births at one reasoning effort. Runs in a lab container.

Usage: python run.py parts|births <input.json> none|low|medium > output.jsonl
The pipeline's own client only ever sends `none`, so the effort is set on the request here.
"""

import concurrent.futures
import json
import sys
import time
from dataclasses import replace

from trend_processor.config import Settings
from trend_processor.processing import topic_facets
from trend_processor.processing.llm_clients import OpenAICompatResponsesClient
from trend_processor.processing.llm_common import LazyClient
from trend_processor.processing.topic_writer import FIRST_INSTRUCTIONS, TopicBirth

MAX_OUTPUT_TOKENS, WORKERS = 12000, 3


def main() -> None:
    """Answer every job and print one JSON line each."""

    kind, path, effort = sys.argv[1:]
    settings = replace(Settings.from_env().llm, max_output_tokens=MAX_OUTPUT_TOKENS)
    send = OpenAICompatResponsesClient._create_completion
    OpenAICompatResponsesClient._create_completion = lambda self, *args: send(self, *args[:-1], {"reasoning_effort": effort})
    data = json.load(open(path))
    analyst, client = topic_facets.LLMFacetAnalyst(settings), LazyClient(settings, None)

    def part_job(job: dict) -> dict:
        """Summarize the parts of one topic on one day."""

        item = topic_facets.SummaryInput(job["subject"], job["matter"], job["latest_day"],
                                         [(topic_facets.FacetName(part["name"], part["description"]), [tuple(post) for post in part["posts"]]) for part in job["parts"]])
        result = analyst.summarize(item)
        return {"status": result.status, "usage": result.usage, "summaries": [result.summaries.get(n) for n in range(len(job["parts"]))]}

    def birth_job(job: dict) -> dict:
        """Write the identity of one new topic."""

        response = client.get().responses.parse(model=settings.resolved_response_model, instructions=FIRST_INSTRUCTIONS, input=job["input"], text_format=TopicBirth,
                                                reasoning={"effort": effort}, max_output_tokens=MAX_OUTPUT_TOKENS, store=False)
        usage = response.usage
        return {"status": response.status, "answer": response.output_parsed and response.output_parsed.model_dump(mode="json"),
                "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens, "reasoning_tokens": usage.output_tokens_details.reasoning_tokens}}

    def one(job: dict) -> dict:
        """Time one job; a failed call is recorded, not raised."""

        start = time.monotonic()
        try:
            row = (part_job if kind == "parts" else birth_job)(job)
        except Exception as error:
            row = {"status": "FAILED", "error": repr(error)[:300], "usage": {}}
        return {"key": job["key"], "effort": effort, "seconds": round(time.monotonic() - start, 1), **row}

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for row in pool.map(one, data if kind == "parts" else data["jobs"]):
            print(json.dumps(row, ensure_ascii=False), flush=True)


main()
