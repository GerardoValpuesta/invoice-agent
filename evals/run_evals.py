"""Run the real pipeline over synthetic invoices with known answers and measure it.

Usage: python evals/run_evals.py          (100 invoices, needs Ollama running)
       python evals/run_evals.py --n 10   (quick run)
"""
import argparse
import json
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from invoice_agent import db, llm, pipeline, synthetic  # noqa: E402
from invoice_agent.models import Invoice, build_invoice  # noqa: E402


def dataset(n: int, seed: int):
    """Yield (filename, file bytes, true fields, injected error). Half XML, half PDF, 30% with an error."""
    rng = random.Random(seed)
    for i in range(n):
        pair = i // 2  # one XML and one PDF per pair, so both formats get the same error mix
        error = synthetic.ERRORS[pair // 10 % 5] if pair % 10 < 3 else None
        truth = synthetic.make_invoice(i, rng, error)
        if i % 2 == 0:
            yield f"eval-{i:03d}.xml", synthetic.to_xml(truth), truth, error
        else:
            yield f"eval-{i:03d}.pdf", synthetic.to_pdf(truth, pair % 3), truth, error


def summarize(rows: list[dict]) -> dict:
    fields = len(Invoice.model_fields)
    done = [r for r in rows if not r["exception"]]
    latencies = sorted(r["latency_s"] for r in rows)
    return {
        "n": len(rows),
        "failures": len(rows) - len(done),
        "field_accuracy": round(sum(fields - len(r["wrong_fields"]) for r in rows) / (fields * len(rows)), 4),
        "exact_invoices": sum(not r["wrong_fields"] for r in rows),
        "correct_routing": sum(r["status"] == r["expected_status"] for r in rows),
        "false_approvals": sum(r["status"] == "approved" and r["expected_status"] == "review" for r in rows),
        "false_reviews": sum(r["status"] == "review" and r["expected_status"] == "approved" for r in rows),
        "latency_s_p50": round(statistics.median(latencies), 3),
        "latency_s_p95": round(latencies[max(0, round(0.95 * len(latencies)) - 1)], 3),
        "latency_s_max": round(latencies[-1], 3),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=ROOT / "evals" / "results.json")
    args = parser.parse_args()

    rows = []
    with tempfile.TemporaryDirectory() as folder:
        os.environ["INVOICE_DB"] = str(Path(folder) / "eval.db")  # never touch the real data

        # Loading the model into memory takes a while; keep that out of the latency numbers.
        print(f"warming up {llm.MODEL} ...")
        started = time.perf_counter()
        pipeline.process("warmup.pdf", synthetic.to_pdf(synthetic.make_invoice(9999, random.Random(0), None), 0))
        warmup_s = round(time.perf_counter() - started, 1)

        for filename, data, truth, error in dataset(args.n, args.seed):
            row = {"file": filename, "injected_error": error,
                   "expected_status": "review" if error else "approved",
                   "status": "failed", "exception": None, "issues": [],
                   "wrong_fields": {name: "no result" for name in Invoice.model_fields}}
            started = time.perf_counter()
            try:
                result = pipeline.process(filename, data)
            except Exception as exc:  # an eval must record failures and keep going
                row["exception"] = f"{type(exc).__name__}: {exc}"
            else:
                expected = build_invoice(truth)
                got = build_invoice(result["data"])
                row.update(status=result["status"], issues=result["issues"], wrong_fields={
                    name: f"expected {value!r}, got {getattr(got, name)!r}"
                    for name, value in expected if getattr(got, name) != value
                })
            row["latency_s"] = round(time.perf_counter() - started, 3)
            trace = db.list_traces(limit=1)[0]
            row["input_tokens"], row["output_tokens"] = trace["input_tokens"], trace["output_tokens"]
            rows.append(row)
            print(f"{len(rows):3}/{args.n} {filename}  {row['status']:8}  {row['latency_s']:6.2f}s  {error or ''}")

    report = {
        "date": db.now(), "model": llm.MODEL, "seed": args.seed, "platform": platform.platform(),
        "warmup_s": warmup_s,
        "all": summarize(rows),
        "xml": summarize([r for r in rows if r["file"].endswith(".xml")]),
        "pdf": summarize([r for r in rows if r["file"].endswith(".pdf")]),
        "problems": [r for r in rows if r["wrong_fields"] or r["status"] != r["expected_status"]],
    }
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for part in ("all", "xml", "pdf"):
        print(part, json.dumps(report[part]))
    print(f"results written to {args.out}")


if __name__ == "__main__":
    main()
