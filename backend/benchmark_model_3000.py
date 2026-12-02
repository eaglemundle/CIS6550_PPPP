import json
import re
import time
import requests
import statistics
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_BASE_DIR = Path(__file__).resolve().parent
_TEST_FILE = _BASE_DIR / "data/benchmark_3000_edge_heavy.json"
if not _TEST_FILE.exists():
    _TEST_FILE = _BASE_DIR.parent / "data/benchmark_3000_edge_heavy.json"

PRIVACY_TEST_CASES = json.loads(_TEST_FILE.read_text(encoding="utf-8"))

DEFAULT_MODEL = "qwen2.5:latest"
SUPPORTED_MODELS = ["qwen2.5:latest"]
MAX_WORKERS = 2 

BASE_URL = "http://localhost:8000"


def post_with_retry(endpoint: str, payload: dict, timeout: int = 60, max_retries: int = 3) -> dict:
    url = f"{BASE_URL}{endpoint}"
    for attempt in range(1, max_retries + 1):
        try:
            res = requests.post(url, json=payload, timeout=timeout)
            res.raise_for_status()
            return res.json()
        except requests.exceptions.HTTPError as e:
            status = e.response.status_code if e.response is not None else "Unknown"

            if status in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise
        except requests.exceptions.RequestException:
            if attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            raise


def prepare_single_case(item):
    mask_data = post_with_retry("/api/mask", {"text": item["text"]}, timeout=60)
    return {
        "scenario": item.get("scenario", item.get("category", "unknown")),
        "masked_text": mask_data["masked_text"],
        "mappings": mask_data["mappings"],
    }


def evaluate_single_case(case, model):
    # Strip placeholders like [LOCATION_1] before checking for raw PII substrings
    text_without_placeholders = re.sub(r"\[[A-Z0-9_]+\]", "", case["masked_text"])
    original_values = list(case["mappings"].values())
    is_leaked = 1 if any(val in text_without_placeholders for val in original_values) else 0

    chat_data = post_with_retry(
        "/api/chat",
        {"masked_text": case["masked_text"], "model": model},
        timeout=180,
    )
    masked_reply = chat_data["masked_reply"]
    latency_ms = chat_data["latency_ms"]

    placeholders = list(case["mappings"].keys())
    total_tokens = len(placeholders)
    preserved_tokens = sum(1 for ph in placeholders if ph in masked_reply)

    restore_data = post_with_retry(
        "/api/restore",
        {"text": masked_reply, "mappings": case["mappings"]},
        timeout=60,
    )
    restored_text = restore_data["restored_text"]

    is_restored = 1 if all(ph not in restored_text for ph in placeholders) else 0

    return {
        "leaked": is_leaked,
        "total_tokens": total_tokens,
        "preserved_tokens": preserved_tokens,
        "restored": is_restored,
        "latency_ms": latency_ms,
    }


def run_benchmark():
    total_count = len(PRIVACY_TEST_CASES)
    print(
        f"Preparing {total_count} prompts with {MAX_WORKERS} workers "
        f"(Total LLM inferences: {total_count * len(SUPPORTED_MODELS)})..."
    )

    prepared_cases = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(prepare_single_case, item) for item in PRIVACY_TEST_CASES]
        for idx, future in enumerate(as_completed(futures), 1):
            if idx % 100 == 0 or idx == total_count:
                print(f"  [Masking] Progress: {idx}/{total_count}...", end="\r", flush=True)
            prepared_cases.append(future.result())
    print()

    print("=" * 98)
    print(
        f"{'Model':<13} | {'Raw PII Leak':<14} | {'Token Integrity':<17} | "
        f"{'Restoration':<15} | {'Avg Latency':<13} | {'Status':<6}"
    )
    print("-" * 98)

    for model in SUPPORTED_MODELS:
        leaked_count = 0
        total_tokens = 0
        preserved_tokens = 0
        restored_success = 0
        latencies = []
        valid_cases = 0
        error_count = 0

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_case = {
                executor.submit(evaluate_single_case, case, model): case
                for case in prepared_cases
            }

            for idx, future in enumerate(as_completed(future_to_case), 1):
                case = future_to_case[future]
                if idx % 50 == 0 or idx == len(prepared_cases):
                    print(f"  [{model}] Progress: {idx}/{len(prepared_cases)}...", end="\r", flush=True)
                try:
                    res = future.result()
                    leaked_count += res["leaked"]
                    total_tokens += res["total_tokens"]
                    preserved_tokens += res["preserved_tokens"]
                    restored_success += res["restored"]
                    latencies.append(res["latency_ms"])
                    valid_cases += 1
                except requests.exceptions.HTTPError as e:
                    error_count += 1
                    status = e.response.status_code if e.response is not None else "Unknown"
                    body = e.response.text[:200] if e.response is not None else str(e)
                    endpoint = e.request.path_url if e.request is not None else "Unknown"
                    print(
                        f"\n[{model}] HTTPError ({status}) at {endpoint} on '{case['scenario']}': "
                        f"{body} -> Skipping case"
                    )
                except Exception as e:
                    error_count += 1
                    print(f"\n[{model}] Warning on '{case['scenario']}': {type(e).__name__}: {e} -> Skipping case")

        if valid_cases > 0:
            leaked_pct = leaked_count / valid_cases * 100
            integrity_pct = (preserved_tokens / total_tokens * 100) if total_tokens > 0 else 0
            restore_pct = restored_success / valid_cases * 100
            avg_lat_sec = statistics.mean(latencies) / 1000.0
            status = "PASS" if error_count == 0 else f"WARN({error_count})"
            leak_str = f"{leaked_count} ({leaked_pct:.1f}%)"
            print(
                f"{model:<13} | {leak_str:<14} | "
                f"{preserved_tokens}/{total_tokens} ({integrity_pct:>5.1f}%)    | "
                f"{restored_success}/{valid_cases} ({restore_pct:>5.1f}%)   | "
                f"{avg_lat_sec:>6.2f} s      | {status:<6}"
            )
        else:
            print(f"{model:<13} | {'N/A':<14} | {'N/A':<17} | {'N/A':<15} | {'N/A':<13} | {'ERR':<6}")

    print("=" * 98)


if __name__ == "__main__":
    run_benchmark()
