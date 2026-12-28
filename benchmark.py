"""End-to-end join and statistics benchmark, excluding disk and HTML."""

from statistics import median
from time import perf_counter

from traceweave import Event, analyze
from traceweave.core import STAGES


def events():
    for i in range(25000):
        for j, stage in enumerate(STAGES):
            yield Event("run", "host", "node", i, stage, i * 1000 + j * 100)


elapsed = []
for _ in range(3):
    start = perf_counter()
    report = analyze(events(), assume_synced=True)
    elapsed.append(perf_counter() - start)
    assert report["trace_count"] == 25000 and not report["flags"]
    assert report["routes"][0]["statistics_us"]["total"]["p99"] == 300
    del report
print(
    f"100,000 events / median {median(elapsed):.3f} s / {100000 / median(elapsed):,.0f} events/s"
)
