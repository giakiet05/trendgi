"""Rebuild, run by run, what REVIEW_TOPICS saw in a stored backtest series."""

import base64
import datetime

import numpy as np

import common
from trend_processor.processing.review_rules import MERGED, REMOVED, WATCH

WINDOW = datetime.timedelta(hours=168)
MIN_SIMILARITY, MIN_SHARED, SAMPLE = 0.85, 0.30, 10
LOOSE = "loose"


def unit(vector):
    """Return a vector scaled to length one."""

    return vector / np.linalg.norm(vector)


def overlap(left, right):
    """Return the part of the smaller set that is also in the other one."""

    return len(left & right) / min(len(left), len(right)) if left and right else 0.0


class Series:
    """One dump of `export_base.py`."""

    def __init__(self, path):
        """Load the dump.

        Args:
            path: JSON file.
        """

        dump = common.read_json(path)
        self.name, self.checks, self.clusters = dump["series"], dump["checks"], dump["clusters"]
        self.run_ids = [run["id"] for run in dump["runs"]]
        self.at = [datetime.datetime.fromisoformat(run["at"]) for run in dump["runs"]]
        self.topics = {topic["id"]: topic for topic in dump["topics"]}
        self.born = {topic["id"]: self.run_ids.index(topic["created_by_run_id"]) for topic in dump["topics"]}
        self.documents = [row[0] for row in dump["documents"]]
        self.content = dict(dump["documents"])
        self.means = [np.frombuffer(base64.b64decode(value), "float32").astype(float) for value in dump["means"]]
        self._centroids = {key: np.frombuffer(base64.b64decode(value), "float32").astype(float) for key, value in dump["centroids"].items()}
        self.posts = {int(run): {tuple(owner.split(">")): slots for owner, slots in owners.items()} for run, owners in dump["posts"].items()}

    def centroid(self, cluster):
        """Return the mean vector of a cluster that belongs to a topic."""

        return self._centroids[f"{cluster['run']}:{cluster['label']}"]

    def held(self, topic_id, run, *, loose, settled=False):
        """Return the document indexes a topic held in one run.

        Args:
            topic_id: Topic.
            run: Run number, from 0.
            loose: Also count the posts attached one by one.
            settled: Read the state after the merges of that run instead of the state its review started from.
        """

        found = set()
        for owner, slots in self.posts[run].items():
            if owner[settled] == topic_id:
                for slot, documents in slots.items():
                    if loose or slot != LOOSE:
                        found.update(documents)
        return found

    def members(self, cluster):
        """Return the sorted document IDs of a cluster that belongs to a topic."""

        return sorted(self.documents[index] for owner, slots in self.posts[cluster["run"]].items() if owner[0] == cluster["decision"]["topic_id"]
                      for index in slots.get(str(cluster["label"]), ()))

    def topic_posts(self, topic_id, run):
        """Return the sorted document IDs in the clusters of a topic, without the posts attached one by one."""

        return sorted(self.documents[index] for index in self.held(topic_id, run, loose=False))

    def window(self, run):
        """Return the runs REVIEW_TOPICS looks back on, the current one included."""

        return [number for number in range(run + 1) if self.at[number] >= self.at[run] - WINDOW]

    def states(self):
        """Yield `(run, earlier, topics)` for every run.

        `earlier` maps every topic that had a cluster before this run to its state at that moment, topics taken down
        included: this is what matching compared new clusters with. `topics` is what the pair review of this run saw: it maps a topic ID to its centroid, the posts it would show, and whether the rule in use lets it be compared.
        Topics of the current run have no identity yet and are left out, as the pipeline does.
        """

        by_run, checks = {}, {}
        for cluster in self.clusters:
            if cluster["decision"].get("topic_id"):
                by_run.setdefault(cluster["run"], {}).setdefault(cluster["decision"]["topic_id"], []).append(cluster)
        for check in self.checks:
            checks.setdefault(check["run"], []).append(check)
        live, gone, outcome = {}, set(), {}
        for run in range(len(self.run_ids)):
            earlier = dict(live)
            for topic_id, clusters in by_run.get(run, {}).items():
                ordered = sorted(clusters, key=lambda cluster: (-cluster["size"], cluster["label"]))
                live[topic_id] = {"centroid": unit(np.average(np.stack([self.centroid(entry) for entry in ordered]), axis=0,
                                                              weights=[entry["size"] for entry in ordered])),
                                  "sample": [document for entry in ordered for document in entry["sample_document_ids"]], "seen": run,
                                  "size": sum(entry["size"] for entry in ordered)}
                gone.discard(topic_id)
            before = dict(outcome)
            for check in checks.get(run, ()):
                if check["kind"] == "MATTER":
                    outcome[check["topic_id"]] = check["outcome"]
                    if check["outcome"] == REMOVED:
                        gone.add(check["topic_id"])
            yield run, earlier, {topic_id: {**state, "sample": state["sample"][:SAMPLE],
                                   # The step reads the topics before it checks them, so a topic cleared in this run still counts as watched.
                                   "sound": before.get(topic_id) != WATCH and outcome.get(topic_id) not in (WATCH, REMOVED)}
                        for topic_id, state in live.items()
                        if topic_id not in gone and self.born[topic_id] < run and self.topics[topic_id]["matter"]
                        and self.at[state["seen"]] >= self.at[run] - WINDOW}
            for check in checks.get(run, ()):
                if check["kind"] == "PAIR" and check["outcome"] == MERGED:
                    keep, drop = live[check["topic_id"]], live.pop(check["other_topic_id"])
                    gone.add(check["other_topic_id"])
                    if keep["seen"] != drop["seen"]:
                        live[check["topic_id"]] = max(keep, drop, key=lambda state: state["seen"])
                        continue
                    first, second = sorted((keep, drop), key=lambda state: -state["size"])
                    live[check["topic_id"]] = {"centroid": unit(np.average(np.stack([first["centroid"], second["centroid"]]), axis=0,
                                                                          weights=[first["size"], second["size"]])),
                                               "sample": first["sample"] + second["sample"], "seen": run, "size": first["size"] + second["size"]}

    def pair_rows(self):
        """Return every pair the agreed rule could ask about, in every run it could, ordered by run and similarity.

        A row says how alike the two topics are, which share of posts they held in common with and without loose posts,
        whether similarity or common posts reach the limits in use (`near`), whether the rule in use lets both be
        compared (`sound`), and which posts each would show.
        """

        rows, order = [], list(self.topics)
        for run, _, topics in self.states():
            ids = [topic_id for topic_id in order if topic_id in topics]
            if len(ids) < 2:
                continue
            centered = np.stack([unit(topics[topic_id]["centroid"] - self.means[run]) for topic_id in ids])
            similarity, window = centered @ centered.T, self.window(run)
            held = {loose: {topic_id: set().union(*(self.held(topic_id, number, loose=loose, settled=number < run) for number in window))
                            for topic_id in ids} for loose in (True, False)}
            found = []
            for later in range(len(ids)):
                for earlier in range(later):
                    keep, drop = ids[earlier], ids[later]
                    alike, shared = round(float(similarity[earlier, later]), 4), round(overlap(held[True][keep], held[True][drop]), 4)
                    near = alike >= MIN_SIMILARITY or shared >= MIN_SHARED
                    if near or self.topics[keep]["name"] == self.topics[drop]["name"]:
                        found.append({"id": f"{self.name}:{run + 1}:{keep[:8]}:{drop[:8]}", "series": self.name, "run": run + 1, "keep": keep,
                                      "drop": drop, "similarity": alike, "shared": shared,
                                      "shared_cluster": round(overlap(held[False][keep], held[False][drop]), 4), "near": near,
                                      "sound": topics[keep]["sound"] and topics[drop]["sound"],
                                      "posts": [topics[keep]["sample"], topics[drop]["sample"]]})
            rows += sorted(found, key=lambda row: (-row["similarity"], row["keep"], row["drop"]))
        return rows
