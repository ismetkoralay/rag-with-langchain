import argparse
import asyncio
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from langchain_core.documents import Document
from langchain_qdrant import RetrievalMode

from sre_assistant.agent.agent import answer_question, build_agent
from sre_assistant.config import settings
from sre_assistant.evals.judges import judge_correctness, judge_faithfulness
from sre_assistant.helpers.document import dedupe_doc_ids
from sre_assistant.llm import get_judge_model
from sre_assistant.retrieval.store import get_vector_store, search
from sre_assistant.retrieval.tools import search_runbooks

from .metrics import hit_at_k, precision_at_k, recall_at_k, reciprocal_rank, refusal_metrics

REPORTS_DIR = Path(__file__).resolve().parents[3] / "evals/reports"


def run_retrieval(dataset_path: str, collection: str, retrieval_mode: RetrievalMode) -> None:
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
    summary = summary.round(3)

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


async def run_agent_items(dataset_path: str, run_limit: int) -> pd.DataFrame:
    agent = build_agent(run_limit=run_limit)
    results = []

    with open(dataset_path, encoding="utf-8") as f:  # noqa: ASYNC230
        for line in f:
            if not line.strip():
                continue

            case = json.loads(line)

            try:
                answer, queries, found, search_count = await answer_question(agent=agent, query=case["question"])
            except Exception as e:  # noqa: BLE001
                results.append(
                    {
                        "id": case["id"],
                        "slice": case["slice"],
                        "decision": "error",
                        "decision_correct": False,
                        "error": repr(e),
                    }
                )
                continue

            expected = set(case["expected_doc_ids"])
            cited = list(dict.fromkeys(answer.citations))  # removes duplicates

            results.append(
                {
                    "id": case["id"],
                    "slice": case["slice"],
                    "query": case["question"],
                    "expected_doc_ids": case["expected_doc_ids"],
                    "queries": queries,
                    "searches": search_count,
                    "found_doc_ids": found,
                    **answer.model_dump(),
                    "retrieval_recall": recall_at_k(found, expected, len(found)),
                    "citation_precision": precision_at_k(cited, expected, len(cited)),
                    "citation_recall": recall_at_k(cited, expected, len(cited)),
                    "invented_citations": [c for c in cited if c not in found],
                    "decision_correct": (answer.decision == "refused") == (case["behaviour"] == "refuse"),
                    "hit_at_k": hit_at_k(found, expected, len(found)),
                }
            )
    return pd.DataFrame(results)


def summarize_agent(df: pd.DataFrame) -> dict[str, float]:
    refused = df["decision"] == "refused"
    should_refuse = df["slice"] == "out_of_scope"
    decision_accuracy = df["decision_correct"].mean()

    answered = df[(df["decision"] == "answered") & ~should_refuse]

    return {
        **refusal_metrics(refused, should_refuse),
        "decision_accuracy": round(decision_accuracy, 3),
        "citation_precision": round(answered["citation_precision"].mean(), 3),
        "citation_recall": round(answered["citation_recall"].mean(), 3),
        "retrieval_recall": round(df["retrieval_recall"].mean(), 3),
        "searches": round(df["searches"].mean(), 3),
        "hit_at_k": round(df["hit_at_k"].mean(), 3),
        "errors": int((df["decision"] == "error").sum()),
    }


async def run_agent(dataset_path: str) -> None:
    for run_limit in [1, 3]:
        df = await run_agent_items(dataset_path, run_limit)

        now = datetime.now()
        run_id = f"{now:%Y-%m-%dT%H%M}_agent_{run_limit}"
        config = {
            "run_id": run_id,
            "timestamp": f"{now:%Y-%m-%dT%H%M}",
            "run_limit": run_limit,
            "chat_model": settings.chat_model,
            "fetch_k": settings.fetch_k,
            "top_k": settings.top_k,
            "git_commit": subprocess.run(  # noqa: ASYNC221
                ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
            ).stdout.strip(),
            "golden_set_path": dataset_path,
            "item_count": len(df),
        }

        run_dir = REPORTS_DIR / "agent_runs" / run_id
        run_dir.mkdir(parents=True)
        df.to_json(run_dir / "items.jsonl", orient="records", lines=True)

        overall = summarize_agent(df)

        (run_dir / "config.json").write_text(json.dumps(config, indent=2))

        cols = ["searches", "hit_at_k", "retrieval_recall", "decision_correct"]
        by_slice = df.groupby("slice")[cols].mean().round(3)

        summary = {
            "overall": overall,
            "by_slice": json.loads(by_slice.to_json(orient="index")),
        }
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))

        row = {"run_id": run_id, "run_limit": run_limit, "chat_model": settings.chat_model, **overall}
        results_csv = REPORTS_DIR / "agent_results.csv"
        pd.DataFrame([row]).to_csv(results_csv, mode="a", header=not results_csv.exists(), index=False)


def load_golden_set(dataset_path: str) -> dict[str, dict[str, Any]]:
    golden_set = {}
    with open(dataset_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            case = json.loads(line)
            golden_set[case["id"]] = case

    return golden_set


def summarize_judge(df: pd.DataFrame) -> dict[str, Any]:
    judged = df[df["error"].isna()]  # answers the judge failed on have no scores

    by_slice = judged.groupby("slice")["correctness"].agg(
        correctness="mean",
        share_4_plus=lambda s: (s >= 4).mean(),
        items="count",
    )

    return {
        "overall": {
            "correctness": round(float(judged["correctness"].mean()), 3),
            "share_4_plus": round(float((judged["correctness"] >= 4).mean()), 3),
            "flagged": int((judged["faithfulness"] == 0).sum()),
            "judged": len(judged),
            "errors": int(df["error"].notna().sum()),
        },
        "by_slice": json.loads(by_slice.round(3).to_json(orient="index")),
    }


async def run_judge_items(run_name: str, golden_set: dict[str, dict[str, Any]]) -> pd.DataFrame:
    results = []
    llm = get_judge_model()
    agent_run_dir = REPORTS_DIR / "agent_runs" / run_name / "items.jsonl"
    with open(agent_run_dir, encoding="utf-8") as f:  # noqa: ASYNC230
        for line in f:
            if not line.strip():
                continue

            case = json.loads(line)
            if case["decision"] != "answered":
                continue

            golden_set_row = golden_set[case["id"]]
            try:
                context = "\n\n".join(search_runbooks.invoke(q) for q in case["queries"][: case["searches"]])
                if not all(f"[{d}]" in context for d in case["found_doc_ids"]):
                    raise ValueError(f"Incorrect context for {case['id']}")

                faithfulness_verdict = await judge_faithfulness(
                    llm, case["id"], golden_set_row["question"], case["answer"], context
                )

                unsupported = [c.claim for c in faithfulness_verdict.claims if not c.supported]

                correctness_verdict = await judge_correctness(
                    llm, case["id"], golden_set_row["question"], case["answer"], golden_set_row["reference_answer"]
                )

            except Exception as e:  # noqa: BLE001
                results.append(
                    {
                        "id": case["id"],
                        "slice": case["slice"],
                        "decision": "error",
                        "error": repr(e),
                    }
                )
                continue

            results.append(
                {
                    "id": case["id"],
                    "slice": case["slice"],
                    "question": golden_set_row["question"],
                    "answer": case["answer"],
                    "reference_answer": golden_set_row["reference_answer"],
                    "expected_doc_ids": case["expected_doc_ids"],
                    "queries": case["queries"],
                    "searches": case["searches"],
                    "found_doc_ids": case["found_doc_ids"],
                    "faithfulness": int(not unsupported),
                    "unsupported": unsupported,
                    "claims": [c.model_dump() for c in faithfulness_verdict.claims],
                    "correctness": correctness_verdict.score,
                    "correctness_reason": correctness_verdict.reason,
                    "error": None,
                }
            )

    return pd.DataFrame(results)


async def run_judge(dataset_path: str, run_name: str) -> None:
    golden_set = load_golden_set(dataset_path)
    df = await run_judge_items(run_name, golden_set)
    now = datetime.now()
    run_id = f"{now:%Y-%m-%dT%H%M}_judge_for_{run_name}"
    config = {
        "run_id": run_id,
        "timestamp": f"{now:%Y-%m-%dT%H%M}",
        "agent_run_name": run_name,
        "golden_set_path": dataset_path,
        "judge_model": settings.judge_model,
        "fetch_k": settings.fetch_k,
        "top_k": settings.top_k,
        "git_commit": subprocess.run(  # noqa: ASYNC221
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        "item_count": len(df),
    }

    run_dir = REPORTS_DIR / "judge_runs" / run_id
    run_dir.mkdir(parents=True)
    df.to_json(run_dir / "items.jsonl", orient="records", lines=True)

    if df["error"].notna().all():
        raise RuntimeError(f"The judge failed on every answer, see {run_dir / 'items.jsonl'}")

    (run_dir / "config.json").write_text(json.dumps(config, indent=2))

    summary = summarize_judge(df)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))

    row = {"run_id": run_id, "agent_run_name": run_name, "judge_model": settings.judge_model, **summary["overall"]}
    results_csv = REPORTS_DIR / "judge_results.csv"
    pd.DataFrame([row]).to_csv(results_csv, mode="a", header=not results_csv.exists(), index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval and agent evaluation")
    parser.add_argument("--collection", default=settings.kb_collection_name)
    parser.add_argument("--mode", type=RetrievalMode, choices=list(RetrievalMode), default=RetrievalMode.DENSE)
    parser.add_argument("--agent", action="store_true", help="Evaluate the agent instead of retrieval")
    parser.add_argument("--judge", action="store_true", help="Run the llm judge to evaluate the given run")
    parser.add_argument("--run", help="Specify the agent run under evals/reports/agent_runs folder")
    args = parser.parse_args()
    dataset_path = "./runbook-copilot/evals/golden_set.jsonl"
    if args.agent:
        print("Running agent evals")
        asyncio.run(run_agent(dataset_path))
    elif args.judge:
        if not args.run:
            parser.error("--judge needs --run <agent run folder>")
        else:
            asyncio.run(run_judge(dataset_path, args.run))
    else:
        print("Running retrieval evals")
        run_retrieval(dataset_path, args.collection, args.mode)
    print("Eval run completed")
