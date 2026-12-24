"""Metadata-only atomization pipeline for hardware research."""

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

import backoff

from atomization.metadata_prompts import (
    METADATA_IDEA_EXTRACTION_PROMPT,
    METADATA_IDEA_RATING_PROMPT,
)
from atomization.storage.backend import StorageBackend
from atomization.utils.errors import (
    extract_json_from_llm_response,
    is_json_error,
    is_retryable_error,
)
from atomization.llm_client import (
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    MissingAPIKeyError,
    ModelPoolExhaustedError,
    ModelPoolTemporaryError,
    allowed_models,
    default_model_for,
    api_key,
    generate,
    model_status,
    redact,
)


MAX_RETRIES = 5

VALID_RELEVANCE = {
    "direct_hardware",
    "hardware_adjacent",
    "out_of_scope",
    "uncertain",
}

VALID_QUALITY = {"strong", "medium", "weak"}


class QuotaExhaustedError(Exception):
    """Raised when every approved model has exhausted its quota."""


def should_give_up(exc):
    """Do not retry permanent pool exhaustion or non-retryable errors."""

    if isinstance(exc, (ModelPoolExhaustedError, MissingAPIKeyError)):
        return True

    if isinstance(exc, ModelPoolTemporaryError):
        return False

    return not (
        is_retryable_error(exc) or is_json_error(exc)
    )


def render_prompt(template: str, values: dict) -> str:
    """Replace named placeholders without interpreting JSON braces."""

    for key, value in values.items():
        template = template.replace(
            "{" + key + "}",
            str(value),
        )

    return template


def filesystem_paper_id(paper_id: str) -> str:
    """Convert DBLP slash-separated IDs to filesystem-safe IDs."""

    if not isinstance(paper_id, str) or not paper_id.strip():
        raise ValueError("Invalid paper_id")

    if "\\" in paper_id:
        raise ValueError(
            f"Unexpected backslash in paper_id: {paper_id}"
        )

    result = paper_id.replace("/", "__")

    if result in {".", ".."} or Path(result).name != result:
        raise ValueError(f"Unsafe paper_id: {paper_id}")

    return result


def load_metadata(path: Path, max_papers: int | None = None):
    """Load only approved metadata fields; ignore all PDF fields."""

    records = []

    with path.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue

            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSON at line {line_number}: {exc}"
                ) from exc

            # Explicit metadata whitelist.
            # PDF URLs and all other input fields are ignored.
            record = {
                "paper_id": raw.get("paper_id"),
                "title": raw.get("title", ""),
                "abstract": raw.get("abstract", ""),
                "keywords": raw.get("keywords", []),
                "conference": raw.get("conference", ""),
                "venue_year": raw.get("venue_year"),
                "venue_track": raw.get("venue_track", ""),
                "authors": raw.get("authors", []),
            }

            if not record["paper_id"]:
                raise ValueError(
                    f"Missing paper_id at JSONL line {line_number}"
                )

            if not str(record["title"]).strip():
                raise ValueError(
                    f"Missing title for paper {record['paper_id']}"
                )

            if not str(record["abstract"]).strip():
                continue

            filesystem_paper_id(str(record["paper_id"]))
            records.append(record)

            if (
                max_papers is not None
                and len(records) >= max_papers
            ):
                break

    return records


def _call_model(
    prompt: str,
    model: str,
    provider: str,
) -> tuple[dict, str]:
    """Call the model pool and return both parsed JSON and actual model."""

    response, actual_model = generate(
        messages=[
            {
                "role": "user",
                "content": prompt,
            }
        ],
        provider=provider,
        model=model,
        return_model=True,
    )

    content = response.choices[0].message.content

    if not isinstance(content, str) or not content.strip():
        raise ValueError("Empty response from language model")

    result = extract_json_from_llm_response(content)

    if not isinstance(result, dict):
        raise ValueError(
            "Model response must be a JSON object"
        )

    return result, actual_model


def _log_backoff(details: dict):
    """Log retry attempts."""

    print(
        f"  Retrying after {details['wait']:.1f}s "
        f"(attempt {details['tries']}/{MAX_RETRIES})",
        flush=True,
    )


@backoff.on_exception(
    backoff.expo,
    Exception,
    max_tries=MAX_RETRIES,
    giveup=should_give_up,
    on_backoff=_log_backoff,
)
def extract_ideas_sync(
    record: dict,
    model: str,
    provider: str,
) -> tuple[dict, str]:
    """Extract research ideas from paper metadata."""

    authors = [
        author.get("display_name", "")
        for author in record.get("authors", [])
        if isinstance(author, dict)
    ]

    prompt = render_prompt(
        METADATA_IDEA_EXTRACTION_PROMPT,
        {
            "title": record["title"],
            "abstract": record["abstract"],
            "keywords": json.dumps(
                record["keywords"],
                ensure_ascii=False,
            ),
            "venue": record["conference"],
            "year": record["venue_year"],
            "authors": ", ".join(authors),
        },
    )

    result, actual_model = _call_model(
        prompt=prompt,
        model=model,
        provider=provider,
    )

    relevance = result.get("paper_relevance")
    ideas = result.get("ideas")

    if relevance not in VALID_RELEVANCE:
        raise ValueError(
            f"Invalid relevance classification: {relevance}"
        )

    if not isinstance(ideas, list):
        raise ValueError(
            "Extraction response has no valid ideas array"
        )

    if any(not isinstance(idea, str) for idea in ideas):
        raise ValueError(
            "Every extracted idea must be a string"
        )

    if relevance in {"out_of_scope", "uncertain"}:
        ideas = []

    result["ideas"] = ideas

    return result, actual_model


@backoff.on_exception(
    backoff.expo,
    Exception,
    max_tries=MAX_RETRIES,
    giveup=should_give_up,
    on_backoff=_log_backoff,
)
def rate_ideas_sync(
    ideas: list[str],
    model: str,
    provider: str,
) -> tuple[dict, str]:
    """Rate and refine extracted research ideas."""

    prompt = render_prompt(
        METADATA_IDEA_RATING_PROMPT,
        {
            "ideas_json": json.dumps(
                ideas,
                indent=2,
                ensure_ascii=False,
            )
        },
    )

    result, actual_model = _call_model(
        prompt=prompt,
        model=model,
        provider=provider,
    )

    ratings = result.get("ratings")

    if not isinstance(ratings, list):
        raise ValueError(
            "Refinement response has no ratings array"
        )

    if len(ratings) != len(ideas):
        raise ValueError(
            f"Expected {len(ideas)} ratings, "
            f"received {len(ratings)}"
        )

    for original, rating in zip(ideas, ratings):
        if not isinstance(rating, dict):
            raise ValueError("Invalid rating entry")

        quality = str(rating.get("quality", "")).strip().lower()
        if quality not in VALID_QUALITY:
            raise ValueError("Invalid idea quality")
        rating["quality"] = quality

        # Models often re-type the idea with tiny whitespace/quote changes.
        # Ratings are positional, so keep the exact original text.
        if _normalize(rating.get("idea")) != _normalize(original):
            rating["idea_as_returned"] = rating.get("idea")
        rating["idea"] = original

        revised = rating.get("revised_idea")

        if revised is not None and not isinstance(revised, str):
            raise ValueError(
                "revised_idea must be a string or null"
            )

        if revised is not None and not revised.strip():
            rating["revised_idea"] = None

    return result, actual_model


def _normalize(text) -> str:
    """Compare idea strings ignoring case, spacing and quote style."""

    text = str(text or "").lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    return " ".join(text.split())


def write_json_atomic(path: Path, data: dict):
    """Write JSON atomically to avoid incomplete checkpoint files."""

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(path.suffix + ".tmp")

    temporary.write_text(
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    temporary.replace(path)


# Optional wall-clock budget (minutes) for scheduled runs, e.g. GitHub Actions: once it is
# reached no new paper is started, in-flight papers finish, and the run exits cleanly.
_BUDGET_MIN = float(os.environ.get("ALIEN_TIME_BUDGET_MIN", "0") or 0)
_DEADLINE = time.time() + _BUDGET_MIN * 60 if _BUDGET_MIN > 0 else None


async def process_paper(
    record: dict,
    storage: StorageBackend,
    semaphore: asyncio.Semaphore,
    model: str,
    provider: str,
    output_dir: Path,
    overwrite: bool = False,
):
    """Process one paper and save its outputs independently."""

    paper_id = str(record["paper_id"])
    fs_id = filesystem_paper_id(paper_id)

    paper_dir = output_dir / fs_id
    ideas_path = paper_dir / "ideas.json"
    refined_path = paper_dir / "refined_ideas.json"
    usage_path = paper_dir / "model_usage.json"

    started = time.time()

    if refined_path.exists() and not overwrite:
        return {
            "paper_id": paper_id,
            "status": "skipped",
            "reason": "already_complete",
        }

    async with semaphore:
        if _DEADLINE is not None and time.time() >= _DEADLINE:
            return {"paper_id": paper_id, "status": "skipped", "reason": "time_budget"}
        try:
            if usage_path.exists() and not overwrite:
                model_usage = json.loads(
                    usage_path.read_text(encoding="utf-8")
                )
            else:
                model_usage = {
                    "extraction_model": None,
                    "rating_model": None,
                }

            # -------------------------
            # Extraction stage
            # -------------------------

            if ideas_path.exists() and not overwrite:
                ideas_data = json.loads(
                    ideas_path.read_text(encoding="utf-8")
                )

                if not model_usage.get("extraction_model"):
                    model_usage["extraction_model"] = (
                        "preexisting/unknown"
                    )

            else:
                ideas_data, extraction_model = await asyncio.to_thread(
                    extract_ideas_sync,
                    record,
                    model,
                    provider,
                )

                model_usage["extraction_model"] = extraction_model

                await storage.save(
                    json.dumps(
                        ideas_data,
                        indent=2,
                        ensure_ascii=False,
                    ),
                    fs_id,
                    "ideas",
                )

                write_json_atomic(
                    usage_path,
                    model_usage,
                )

            relevance = ideas_data["paper_relevance"]
            ideas = ideas_data["ideas"]

            # -------------------------
            # Rating stage
            # -------------------------

            if ideas:
                refined_data, rating_model = await asyncio.to_thread(
                    rate_ideas_sync,
                    ideas,
                    model,
                    provider,
                )
            else:
                refined_data = {"ratings": []}
                rating_model = None

            model_usage["rating_model"] = rating_model
            model_usage["updated_at"] = time.strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            write_json_atomic(
                usage_path,
                model_usage,
            )

            # Preserve the existing rating schema.
            # Only extend its existing _metadata object.
            refined_data["_metadata"] = {
                "paper_id": paper_id,
                "paper_relevance": relevance,
                "relevance_rationale": ideas_data.get(
                    "relevance_rationale",
                    "",
                ),
                "title": record["title"],
                "conference": record["conference"],
                "venue_year": record["venue_year"],
                "venue_track": record["venue_track"],
                "authors": record["authors"],
                "idea_count": len(ideas),
                "models": {
                    "extraction": model_usage["extraction_model"],
                    "rating": model_usage["rating_model"],
                },
            }

            await storage.save(
                json.dumps(
                    refined_data,
                    indent=2,
                    ensure_ascii=False,
                ),
                fs_id,
                "refined_ideas",
            )

            return {
                "paper_id": paper_id,
                "status": "success",
                "relevance": relevance,
                "ideas": len(ideas),
                "ratings": len(refined_data["ratings"]),
                "extraction_model": model_usage["extraction_model"],
                "rating_model": model_usage["rating_model"],
                "seconds": round(time.time() - started, 2),
            }

        except (ModelPoolExhaustedError, MissingAPIKeyError) as exc:
            raise QuotaExhaustedError(str(exc)) from exc

        except Exception as exc:
            return {
                "paper_id": paper_id,
                "status": "failed",
                "error": str(exc),
                "seconds": round(time.time() - started, 2),
            }


async def run(args):
    """Run metadata atomization over the input JSONL file."""

    input_path = Path(args.input)
    output_dir = Path(args.output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    records = load_metadata(
        input_path,
        args.max_papers,
    )

    # Fail fast (once) instead of recording every paper as failed.
    api_key()

    print("=" * 70)
    print("Hardware Metadata Atomization")
    print("=" * 70)
    print(f"Input:         {input_path}")
    print(f"Output:        {output_dir}")
    print(f"Records:       {len(records)}")
    print(f"Provider:      {args.provider}")
    print(f"Preferred:     {args.model}")
    print(f"Concurrency:   {args.concurrency}")
    print("Model pool:")

    for model_name in allowed_models():
        print(f"  - {model_name}")

    print("PDF access:    DISABLED")
    print("Paid fallback: DISABLED")
    print("=" * 70)

    storage = StorageBackend(str(output_dir))
    semaphore = asyncio.Semaphore(args.concurrency)

    results = []

    tasks = [
        asyncio.create_task(
            process_paper(
                record=record,
                storage=storage,
                semaphore=semaphore,
                model=args.model,
                provider=args.provider,
                output_dir=output_dir,
                overwrite=args.overwrite,
            )
        )
        for record in records
    ]

    quota_exhausted = False
    stop_reason = None

    try:
        for completed, task in enumerate(
            asyncio.as_completed(tasks),
            1,
        ):
            result = await task
            results.append(result)
            if result["status"] == "skipped":
                continue  # already done, or outside the time budget: nothing new to log

            line = (
                f"[{completed}/{len(tasks)}] "
                f"{result['paper_id']} | {result['status']}"
            )

            if result["status"] == "success":
                line += (
                    f" | {result.get('relevance')}"
                    f" | ideas={result.get('ideas')}"
                    f" | extraction={result.get('extraction_model')}"
                    f" | rating={result.get('rating_model')}"
                )
            elif result["status"] == "failed":
                line += f" | {result.get('error')}"

            print(line, flush=True)

            log_path = output_dir / "progress.jsonl"

            with log_path.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        result,
                        ensure_ascii=False,
                    ) + "\n"
                )

    except QuotaExhaustedError as exc:
        quota_exhausted = True
        stop_reason = redact(exc)[:1500]

        print("\n" + "!" * 70)
        print("STOPPED: NO USABLE MODEL (quota spent, or bad/missing API key)")
        print(redact(exc))
        print("Stopping the pipeline and preserving completed work.")
        print("!" * 70)

        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

    counts = {
        "success": sum(
            r["status"] == "success"
            for r in results
        ),
        "skipped": sum(
            r["status"] == "skipped"
            for r in results
        ),
        "failed": sum(
            r["status"] == "failed"
            for r in results
        ),
    }

    relevance_counts = {}

    for result in results:
        relevance = result.get("relevance")

        if relevance:
            relevance_counts[relevance] = (
                relevance_counts.get(relevance, 0) + 1
            )

    models_used = {}

    for result in results:
        for stage in ("extraction_model", "rating_model"):
            model_name = result.get(stage)

            if model_name:
                models_used[model_name] = (
                    models_used.get(model_name, 0) + 1
                )

    pool_status = model_status()

    pool_summary = {
        name: {
            "requests": state["requests"],
            "successes": state["successes"],
            "errors": state["errors"],
            "exhausted": state["exhausted"],
            "disabled": state["disabled"],
            "last_error": state["last_error"],
        }
        for name, state in pool_status.items()
    }

    summary = {
        "input": str(input_path),
        "output": str(output_dir),
        "provider": args.provider,
        "preferred_model": args.model,
        "models_used": models_used,
        "model_pool_status": pool_summary,
        "total_requested": len(records),
        "total_completed": len(results),
        "counts": counts,
        "relevance_counts": relevance_counts,
        "pdf_access": False,
        "paid_fallback": False,
        "quota_exhausted": quota_exhausted,
        "stop_reason": stop_reason,
        "completed_at": time.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    }

    write_json_atomic(
        output_dir / "summary.json",
        summary,
    )

    print("\nFinal summary:")
    print(json.dumps(summary, indent=2))

    if quota_exhausted:
        print(
            "\nThe run stopped because no approved models were "
            "available. Rerun later to resume."
        )
    elif counts["failed"]:
        print(
            f"\n{counts['failed']} papers failed. "
            "Rerun the same command to resume."
        )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Atomize hardware research papers "
            "using metadata only."
        )
    )

    parser.add_argument(
        "input",
        help="Input JSONL file containing paper metadata",
    )

    parser.add_argument(
        "--output-dir",
        default="metadata_papers",
    )

    parser.add_argument(
        "--provider",
        choices=["gemini"],
        default=DEFAULT_PROVIDER,
        help="Gemini API only; paid and local fallbacks are disabled",
    )

    parser.add_argument(
        "--model",
        default=None,
        help="Preferred starting model from the approved model pool",
    )

    parser.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="Papers in flight; the model pool paces the actual request rate",
    )

    parser.add_argument(
        "--max-papers",
        type=int,
        default=None,
    )

    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Reprocess papers even if outputs already exist",
    )

    args = parser.parse_args()

    if args.concurrency < 1:
        parser.error("--concurrency must be at least 1")

    if args.max_papers is not None and args.max_papers < 1:
        parser.error("--max-papers must be positive")

    try:
        args.model = args.model or default_model_for(args.provider)
    except ValueError as exc:
        parser.error(str(exc))

    if args.model not in allowed_models():
        parser.error(
            f"Model is not in the approved free-tier pool: {args.model}"
        )

    try:
        asyncio.run(run(args))
    except MissingAPIKeyError as exc:
        raise SystemExit(f"\n{exc}")


if __name__ == "__main__":
    main()