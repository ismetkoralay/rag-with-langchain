import argparse
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd
from langchain_core.documents import Document
from langchain_qdrant import RetrievalMode

from sre_assistant.config import settings
from sre_assistant.helpers.document import dedupe_doc_ids
from sre_assistant.retrieval.store import get_vector_store, search

from .metrics import hit_at_k, precision_at_k, recall_at_k, reciprocal_rank

REPORTS_DIR = Path(__file__).resolve().parents[3] / "evals/reports"


def run(dataset_path: str, collection: str, retrieval_mode: RetrievalMode) -> None:
    vector_store = get_vector_store(collection, retrieval_mode)
    k = settings.top_k
    results = []
    ingest_info: dict[str, str | int] = {}
    item_count = 0

    with open(dataset_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item_count += 1
            current = json.loads(line)
            search_results = search(vector_store, current["question"], k, settings.fetch_k)
            retrieved_docs: list[Document] = []
            for doc, score in search_results:
                doc.metadata["score"] = score
                retrieved_docs.append(doc)

            if not ingest_info and len(retrieved_docs) > 0:
                ingest_info = retrieved_docs[0].metadata["ingest"]

            deduped_doc_ids = dedupe_doc_ids(retrieved_docs)
            expected_doc_ids = set(current["expected_doc_ids"])

            hit_at_k_score = hit_at_k(deduped_doc_ids, expected_doc_ids, k)
            recall_at_k_score = recall_at_k(deduped_doc_ids, expected_doc_ids, k)
            precision_at_k_score = precision_at_k(deduped_doc_ids, expected_doc_ids, k)
            reciprocal_rank_score = reciprocal_rank(deduped_doc_ids, expected_doc_ids)

            results.append(
                {
                    "id": current["id"],
                    "slice": current["slice"],
                    "query": current["question"],
                    "expected_doc_ids": current["expected_doc_ids"],
                    "retrieved_doc_ids": [doc.metadata["doc_id"] for doc in retrieved_docs],
                    "deduped_doc_ids": deduped_doc_ids,
                    "scores": [round(d.metadata["score"], 3) for d in retrieved_docs],
                    "top_score": retrieved_docs[0].metadata["score"],
                    "hit_at_k": hit_at_k_score,
                    "recall_at_k": recall_at_k_score,
                    "precision_at_k": precision_at_k_score,
                    "reciprocal_rank": reciprocal_rank_score,
                }
            )
    df = pd.DataFrame(results)

    summary = df.groupby("slice")[["hit_at_k", "recall_at_k", "precision_at_k", "reciprocal_rank", "top_score"]].mean()
    summary.loc["all_answerable"] = df[df["slice"] != "out_of_scope"][
        ["hit_at_k", "recall_at_k", "precision_at_k", "reciprocal_rank", "top_score"]
    ].mean()
    summary.round(3)

    now = datetime.now()
    run_id = f"{now:%Y-%m-%dT%H%M}_{retrieval_mode.value}_{ingest_info['chunker']}"
    config = {
        "run_id": run_id,
        "timestamp": f"{now:%Y-%m-%dT%H%M}",
        "collection": collection,
        "mode": retrieval_mode,
        **ingest_info,
        "fetch_k": settings.fetch_k,
        "top_k": settings.top_k,
        "git_commit": subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        "golden_set_path": dataset_path,
        "item_count": item_count,
    }

    run_dir = REPORTS_DIR / "runs" / run_id
    run_dir.mkdir(parents=True)

    (run_dir / "config.json").write_text(json.dumps(config, indent=2))
    summary.to_json(run_dir / "summary.json", orient="index", indent=2)
    df.to_json(run_dir / "items.jsonl", orient="records", lines=True)

    row = {
        "run_id": run_id,
        "collection": collection,
        "mode": retrieval_mode,
        "chunker": config["chunker"],
        **summary.loc["all_answerable"].to_dict(),
    }
    results_csv = REPORTS_DIR / "results.csv"
    pd.DataFrame([row]).to_csv(results_csv, mode="a", header=not results_csv.exists(), index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest knowledge base docs into Qdrant")
    parser.add_argument("--collection", default=settings.kb_collection_name)
    parser.add_argument("--mode", type=RetrievalMode, choices=list(RetrievalMode), default=RetrievalMode.DENSE)
    args = parser.parse_args()
    run("./runbook-copilot/evals/golden_set.jsonl", args.collection, args.mode)
    print("Eval run completed")
