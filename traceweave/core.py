"""CSV ingestion, clock calibration and causal message joins."""

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Iterable

STAGES = ("send", "receive", "start", "finish")
HEADER = ("session", "source", "target", "seq", "stage", "time_us")
SYNC = ("device", "t1", "t2", "t3", "t4")
INTERVALS = {
    "transport": ("send", "receive"),
    "queue": ("receive", "start"),
    "processing": ("start", "finish"),
    "total": ("send", "finish"),
}


@dataclass(frozen=True, slots=True)
class Event:
    session: str
    source: str
    target: str
    seq: int
    stage: str
    time_us: int
    origin: str = ""

    def __post_init__(self):
        for name in (self.session, self.source, self.target):
            if not isinstance(name, str) or not name.strip():
                raise ValueError("blank session or device")
        if self.stage not in STAGES:
            raise ValueError(f"unknown stage {self.stage!r}")
        if type(self.seq) is not int or not 0 <= self.seq < 2**64:
            raise ValueError("invalid sequence number")
        if type(self.time_us) is not int or not -(2**63) <= self.time_us < 2**63:
            raise ValueError("invalid timestamp")


def rows(path, fields):
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if tuple(next(reader, [])) != fields:
            raise ValueError(f"{path.name}: expected {','.join(fields)}")
        for row in reader:
            if not row:
                continue
            origin = f"{path.name}:{reader.line_num}"
            if len(row) != len(fields):
                raise ValueError(f"{origin}: expected {len(fields)} columns")
            yield origin, row


def read_events(paths):
    for path in paths:
        for origin, (session, src, dst, seq, stage, t) in rows(path, HEADER):
            try:
                yield Event(session, src, dst, int(seq), stage, int(t), origin)
            except ValueError as e:
                raise ValueError(f"{origin}: {e}") from e


def estimate_offsets(path, reference):
    """Device minus reference, in microseconds. Choose minimum network RTT."""
    if not reference.strip():
        raise ValueError("reference device required")
    result = {reference: {"offset_us": 0, "uncertainty_us": 0, "rtt_us": 0}}
    for origin, (dev, *ticks) in rows(path, SYNC):
        try:
            t1, t2, t3, t4 = map(int, ticks)
        except ValueError as e:
            raise ValueError(f"{origin}: invalid timestamp") from e
        rtt = (t4 - t1) - (t3 - t2)
        if not dev.strip() or dev == reference or t4 < t1 or t3 < t2 or rtt < 0:
            raise ValueError(f"{origin}: invalid sync exchange")
        if dev not in result or result[dev]["rtt_us"] > rtt:
            result[dev] = {
                "offset_us": ((t2 - t1) + (t3 - t4)) // 2,
                "uncertainty_us": (rtt + 1) // 2,
                "rtt_us": rtt,
            }
    return result


def distribution(values):
    xs = sorted(values)
    n = len(xs)
    return {
        "n": n,
        **{f"p{p}": xs[(p * n + 99) // 100 - 1] if n else None for p in (50, 95, 99)},
    }


def _mark_reordering(records):
    """Equal receive timestamps do not impose an order."""
    received = sorted(
        (
            r
            for r in records
            if "receive" in r["times_us"] and "duplicate:receive" not in r["flags"]
        ),
        key=lambda r: r["times_us"]["receive"],
    )
    high = -1
    for _, same in groupby(received, key=lambda r: r["times_us"]["receive"]):
        next_high = high
        for r in same:
            if r["seq"] < high:
                r["flags"].append("out_of_order")
            next_high = max(next_high, r["seq"])
        high = next_high


def analyze(
    events: Iterable[Event], *, clocks=None, assume_synced=False, budget_us=None
):
    """One record per (session, source, target, seq). Never infer silent losses."""
    if clocks is not None and assume_synced:
        raise ValueError("choose one clock policy")
    if budget_us is not None and (type(budget_us) is not int or budget_us < 0):
        raise ValueError("invalid budget")
    clocks = clocks or {}
    grouped = defaultdict(lambda: defaultdict(list))
    n = 0
    for e in events:
        n += 1
        grouped[(e.session, e.source, e.target, e.seq)][e.stage].append(e)
    if not n:
        raise ValueError("no events")
    by_route = defaultdict(list)
    for (session, src, dst, seq), parts in sorted(grouped.items()):
        cross = src != dst
        calibrated = src in clocks and dst in clocks
        comparable = not cross or assume_synced or calibrated
        uncertainty = 0
        if calibrated and cross:
            uncertainty = sum(clocks[d]["uncertainty_us"] for d in (src, dst))
        flags = []
        times = {}
        evidence = []
        for stage in STAGES:
            rows = parts.get(stage, [])
            if not rows:
                flags.append("missing:" + stage)
                continue
            device = src if stage == "send" else dst
            offset = clocks.get(device, {}).get("offset_us", 0)
            if len(rows) > 1:
                flags.append("duplicate:" + stage)
            else:
                times[stage] = rows[0].time_us - offset
            for e in rows:
                evidence.append(
                    dict(stage=stage, device=device, raw_us=e.time_us, origin=e.origin)
                )
        if not comparable:
            flags.append("clock_unknown")
        durations = {}
        for name, (a, b) in INTERVALS.items():
            value = None
            if a in times and b in times and (a != "send" or comparable):
                duration = times[b] - times[a]
                if duration < 0:
                    flags.append("negative:" + name)
                else:
                    value = duration
            durations[name] = value
        total = durations["total"]
        if total is not None and budget_us is not None:
            if total - uncertainty > budget_us:
                flags.append("over_budget")
            elif total + uncertainty > budget_us:
                flags.append("budget_uncertain")
        by_route[(session, src, dst)].append(
            dict(
                session=session,
                source=src,
                target=dst,
                seq=seq,
                times_us=times,
                durations_us=durations,
                uncertainty_us=uncertainty if comparable else None,
                flags=flags,
                events=evidence,
            )
        )
    traces = []
    summaries = []
    for (session, src, dst), records in by_route.items():
        _mark_reordering(records)
        traces.extend(records)
        stats = {
            k: distribution(
                v for r in records if (v := r["durations_us"][k]) is not None
            )
            for k in INTERVALS
        }
        summaries.append(
            dict(
                session=session,
                source=src,
                target=dst,
                count=len(records),
                statistics_us=stats,
            )
        )
    flags = Counter(f for r in traces for f in r["flags"])
    return dict(
        schema=1,
        event_count=n,
        trace_count=len(traces),
        budget_us=budget_us,
        clock_policy="assumed"
        if assume_synced
        else ("calibrated" if clocks else "local only"),
        clocks=clocks,
        flags=dict(sorted(flags.items())),
        routes=summaries,
        traces=traces,
    )
