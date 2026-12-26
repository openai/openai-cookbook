"""Trusted input snapshots, edit operations and expected local results."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

MODEL = "gpt-6.3-astra"
EMBEDDING_MODEL = "text-embedding-3-large"
DATA = Path(__file__).resolve().parents[1] / "data" / "docs"


@dataclass(frozen=True)
class Case:
    name: str
    digest: str
    edits: tuple[str, ...]
    expected: str


CASES = (
    Case(
        "qdrant_embeddings_search",
        "9281d6d88dffad1202647f02aef0605569e491d1c5929145bb38e04e07ad22c1",
        ("query_points",),
        "Modern art in Europe: 1.000",
    ),
    Case(
        "getting_started_evals",
        "af071d6e9f4b5a0ee7d50d6a0c03097947cb53549831bf39b116b5e0eea37ab1",
        ("eval_requests", "score_locally"),
        "2 answers, 1 correct",
    ),
    Case(
        "knowledge_retrieval",
        "1ab1296884af8495890434cc51f3ca9661780692cc559fed08cd752eda64bbcb",
        ("chat_model", "responses_tool", "show_retrieval"),
        "PPO for sequence generation: PPO stabilizes policy updates with clipped objectives.",
    ),
)

# Codex can select a named operation. Only this file supplies replacement code.
EDITS = {
    "query_points": "Update the embedding model and call the local query_points method.",
    "eval_requests": "Replace the outdated model and Evals CLI with local Responses request bodies.",
    "score_locally": "Compare sample answers to the ideals without an external results file.",
    "chat_model": "Update the retrieval model.",
    "responses_tool": "Use a strict function tool in a local Responses request body.",
    "show_retrieval": "Print the result of looking up and summarizing a paper.",
}


def read_cells(case):
    raw = (DATA / f"{case.name}_pre_repair.ipynb").read_text(encoding="utf-8")
    if hashlib.sha256(raw.encode()).hexdigest() != case.digest:
        raise ValueError(f"Review the changed fixture before running {case.name}.")
    return [
        "".join(c["source"]).strip()
        for c in json.loads(raw)["cells"]
        if c["cell_type"] == "code"
    ]


def change_model(cell, variable, model):
    return "\n".join(
        f'{variable} = "{model}"' if line.startswith(f"{variable} =") else line
        for line in cell.splitlines()
    )


def build_script(case, applied):
    """Build from the pinned input every time. Never splice in model text."""
    if not set(applied).issubset(case.edits):
        raise ValueError("Edit doesn't belong to this case.")
    setup, first, second, last = read_cells(case)
    if "query_points" in applied:
        setup = change_model(setup, "EMBEDDING_MODEL", EMBEDDING_MODEL)
        last = """def query_qdrant(query, collection_name, vector_name="title", top_k=3):
    return qdrant.query_points(
        collection_name=collection_name, query=embed(query), using=vector_name, limit=top_k
    )

score, article = query_qdrant("Modern art in Europe", "Articles")[0]
print(f'{article["title"]}: {score:.3f}')"""
    if "eval_requests" in applied:
        setup = change_model(setup, "MODEL", MODEL)
        second = """requests = [{"model": MODEL, "input": row["input"]} for row in eval_rows]"""
    if "score_locally" in applied:
        last = """answers = ["SELECT Id FROM cars_data WHERE Horsepower > 100", "SELECT 0"]
correct = sum(answer == row["ideal"] for answer, row in zip(answers, eval_rows, strict=True))
print(f"{len(answers)} answers, {correct} correct")"""
    if "chat_model" in applied:
        setup = change_model(setup, "GPT_MODEL", MODEL)
    if "responses_tool" in applied:
        last = """tool = {
    "type": "function",
    "name": "get_articles",
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
}
request = {"model": GPT_MODEL, "input": "How does PPO work?", "tools": [tool]}"""
    if "show_retrieval" in applied:
        second = second.replace(
            'read_article_and_summarize("ppo sequence generation")',
            'print(read_article_and_summarize("ppo sequence generation"))',
        )
    return "\n\n".join((setup, first, second, last)) + "\n"
