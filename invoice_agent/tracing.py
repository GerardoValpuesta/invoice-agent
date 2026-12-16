"""One Trace per run (an ingest or a question): steps, error, tokens, latency, cost."""
import json
import os
import time
from contextlib import contextmanager
from decimal import Decimal

from . import db


class Trace:
    def __init__(self):
        self.steps = []
        self.error = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.start = time.perf_counter()

    def step(self, message: str) -> None:
        elapsed = int((time.perf_counter() - self.start) * 1000)
        self.steps.append(f"{elapsed} ms  {message}")

    def cost(self) -> Decimal:
        # Local models are free; set these to a provider's prices to see what it would cost.
        price_in = Decimal(os.getenv("COST_PER_INPUT_TOKEN", "0"))
        price_out = Decimal(os.getenv("COST_PER_OUTPUT_TOKEN", "0"))
        return self.input_tokens * price_in + self.output_tokens * price_out


@contextmanager
def traced(kind: str, name: str):
    """Yield a Trace and save it at the end, also when the run fails."""
    trace = Trace()
    try:
        yield trace
    except Exception as error:
        trace.error = f"{type(error).__name__}: {error}"
        raise
    finally:
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO traces (kind, name, steps, error, input_tokens, output_tokens,
                                       cost, latency_ms, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (kind, name, json.dumps(trace.steps), trace.error, trace.input_tokens,
                 trace.output_tokens, str(trace.cost()),
                 int((time.perf_counter() - trace.start) * 1000), db.now()),
            )
