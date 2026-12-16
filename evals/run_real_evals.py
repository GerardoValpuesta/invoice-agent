"""Run XML parsing and validation over a private folder of real CFDIs.

Usage: python evals/run_real_evals.py <folder>
Only counts are printed and saved: no file names, amounts, names or tax IDs.
"""
import json
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from invoice_agent.extract import parse_xml  # noqa: E402
from invoice_agent.models import build_invoice  # noqa: E402
from invoice_agent.validation import validate  # noqa: E402


def category(issue: str) -> str:
    # Some messages embed values from the invoice; keep only the rule name.
    return issue if issue.startswith("missing") else issue.split(":")[0]


def main(folder: Path) -> dict:
    types, reasons, errors, with_local_taxes = Counter(), Counter(), Counter(), Counter()
    approved = review = rejected = 0
    files = [p for p in folder.rglob("*") if p.suffix.lower() == ".xml"]
    start = time.perf_counter()

    for path in files:
        try:
            data = path.read_bytes()
            kind = ET.fromstring(data).get("TipoDeComprobante", "none")
        except Exception as error:  # only the class: messages can quote the path or the file
            errors[type(error).__name__] += 1
            continue
        types[kind if kind in {"I", "E", "P", "N", "T"} else "other"] += 1
        if kind != "I":
            try:
                parse_xml(data)
            except ValueError:
                rejected += 1
            except Exception as error:
                errors[type(error).__name__] += 1
            continue
        try:
            issues = validate(build_invoice(parse_xml(data)))
        except Exception as error:  # only the class: messages can quote the file
            errors[type(error).__name__] += 1
            continue
        approved += not issues
        review += bool(issues)
        reasons.update({category(issue) for issue in issues})
        if issues and b"ImpuestosLocales" in data:
            with_local_taxes["review_with_local_taxes"] += 1

    return {
        "files": len(files),
        "by_type": dict(types),
        "income": {"auto_approved": approved, "sent_to_review": review,
                   "review_reasons": dict(reasons), **with_local_taxes},
        "not_income_rejected": rejected,
        "errors": dict(errors),
        "seconds": round(time.perf_counter() - start, 2),
    }


if __name__ == "__main__":
    results = main(Path(sys.argv[1]))
    text = json.dumps(results, indent=2)
    (ROOT / "evals" / "real_results.json").write_text(text + "\n", encoding="utf-8")
    print(text)
