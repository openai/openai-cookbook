"""Cluster directed handoffs, then look up each group's saved grades."""

from collections import Counter, defaultdict
from itertools import batched

import numpy as np
from sklearn.cluster import HDBSCAN
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfTransformer
from sklearn.preprocessing import normalize

from .data_prep import Trace

MODEL = "text-embedding-3-small"
DIMENSIONS = 256


def signatures(traces: list[Trace]) -> list[str]:
    """Keep direction and repetitions, but ignore the order of parallel branches."""
    return [
        "; ".join(
            f"{edge} ({amount})" for edge, amount in sorted(Counter(t.handoffs).items())
        )
        for t in traces
    ]


def embed(documents: list[str], client) -> tuple[np.ndarray, int]:
    # Embed identical documents just once. Restore all occurrences before clustering.
    vectors = {}
    tokens = 0
    for batch in batched(dict.fromkeys(documents), 64, strict=False):
        response = client.embeddings.create(
            model=MODEL,
            input=list(batch),
            dimensions=DIMENSIONS,
            encoding_format="float",
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        if [item.index for item in ordered] != list(range(len(batch))):
            raise ValueError("Missing or repeated embedding index.")
        for text, item in zip(batch, ordered, strict=True):
            vector = np.asarray(item.embedding, dtype=float)
            if (
                vector.shape != (DIMENSIONS,)
                or not np.isfinite(vector).all()
                or not np.isclose(np.linalg.norm(vector), 1, atol=0.01)
            ):
                raise ValueError("Expected one unit vector for each signature.")
            vectors[text] = vector
        if response.usage.total_tokens <= 0:
            raise ValueError("Missing embedding usage.")
        tokens += response.usage.total_tokens
    return np.stack([vectors[text] for text in documents]), tokens


def cluster(traces: list[Trace], client=None) -> tuple[list[int], int]:
    if client is None:
        # Each directed handoff is one term, even when the agent name is long.
        counts = DictVectorizer().fit_transform([Counter(t.handoffs) for t in traces])
        vectors = TfidfTransformer().fit_transform(counts).toarray()
        tokens = 0
    else:
        vectors, tokens = embed(signatures(traces), client)
    labels = HDBSCAN(min_cluster_size=20, min_samples=5).fit_predict(normalize(vectors))
    return labels.tolist(), tokens


def overview(group: list[Trace]) -> dict:
    failures = (
        sum(bool(t.failures) for t in group) if group[0].failures is not None else None
    )
    return {"traces": len(group), "failed": failures}


def example(trace: Trace) -> dict:
    return {
        "run_id": trace.run_id,
        "scenario": trace.scenario,
        "failed_checks": trace.failures,
        "inspection_window": trace.window,
    }


def inspect_group(group: list[Trace]) -> dict:
    failed = [t for t in group if t.failures]
    passed = [t for t in group if t.failures == ()]
    candidates = failed or group
    checks = Counter(check for t in failed for check in t.failures)
    # Count a handoff at most once per run, even if the agent retried it.
    edges = Counter(edge for t in candidates for edge in sorted(set(t.handoffs)))
    if failed and passed:
        # Prefer any within-scenario pair. Use run IDs to break ties.
        passing_scenarios = {t.scenario for t in passed}
        failure = min(
            failed, key=lambda t: (t.scenario not in passing_scenarios, t.run_id)
        )
        control = min(passed, key=lambda t: (t.scenario != failure.scenario, t.run_id))
        examples = [example(failure), example(control)]
    else:
        examples = [example(candidates[0])]
    scenarios = defaultdict(list)
    for trace in group:
        scenarios[trace.scenario].append(trace)
    return {
        "scenarios": {
            name: overview(items) for name, items in sorted(scenarios.items())
        },
        "failed_checks": dict(checks.most_common()),
        "inspection_pool": "failed" if failed else "all",
        "pool_size": len(candidates),
        "common_handoffs": {
            edge: {"in_pool": count, "in_group": sum(edge in t.handoffs for t in group)}
            for edge, count in edges.most_common(5)
        },
        "examples": examples,
    }


def summarize(traces: list[Trace], labels: list[int]) -> dict:
    if not traces or len({t.failures is None for t in traces}) != 1:
        raise ValueError("Provide either fully graded or explicitly ungraded data.")
    groups = defaultdict(list)
    for trace, label in zip(traces, labels, strict=True):
        groups[label].append(trace)
    noise = groups.pop(-1, [])
    ranking = [{"cluster": key, **overview(group)} for key, group in groups.items()]
    ranking.sort(key=lambda r: (-(r["failed"] or 0), -r["traces"], r["cluster"]))
    return {
        "population": overview(traces),
        "unclustered": overview(noise)
        if noise
        else {"traces": 0, "failed": None if traces[0].failures is None else 0},
        "patterns": ranking,
        "top_pattern": inspect_group(groups[ranking[0]["cluster"]])
        if ranking
        else None,
    }
