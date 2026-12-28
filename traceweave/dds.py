"""Read sampled DDS dashboards without synthesizing message-level traces."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from .core import distribution

COUNTERS = ("samples_total", "deadline_missed_total", "liveliness_changes_total")
FLAGS = (
    "stale",
    "future",
    "age_mismatch",
    "source_rewind",
    "counter_reset",
    "deadline_missed",
    "observer_gap",
    "absent",
)


def frames(path):
    """Yield physical line numbers or one-based frame numbers for recordings."""
    path = Path(path)
    with path.open(encoding="utf-8-sig") as stream:
        if path.suffix.lower() == ".json":
            doc = json.load(stream)
            if (
                not isinstance(doc, dict)
                or doc.get("format") != "dds-dashboard-recording/1"
                or not isinstance(doc.get("frames"), list)
            ):
                raise ValueError(
                    "expected dds-dashboard-recording/1 with a frames array"
                )
            yield from enumerate(doc["frames"], 1)
        else:
            for i, line in enumerate(stream, 1):
                # ZRDDS writes a plain-text banner before the JSON snapshots.
                if line.lstrip().startswith("{"):
                    try:
                        yield i, json.loads(line)
                    except ValueError as e:
                        raise ValueError(f"line {i}: invalid JSON") from e


def integer(row, key):
    x = row.get(key)
    if type(x) is not int or x < 0 or x > 2**63 - 1:
        raise ValueError(f"expected nonnegative integer {key}")
    return x


def objects(seq):
    if not isinstance(seq, list) or not all(isinstance(x, dict) for x in seq):
        raise ValueError("expected an array of objects")
    return seq


def scan(source, *, stale_ms=250, gap_ms=300):
    """Inspect one observer session. Age percentiles are weighted by snapshots."""
    if stale_ms < 0 or gap_ms < 0:
        raise ValueError("negative threshold")
    vehicles = defaultdict(list)
    topics = {}
    counts = Counter()
    incidents = []
    last = {}
    first = None
    prev = None
    identity = None
    active = set()
    n = 0

    def flag(kind, subject, value):
        counts[kind] += 1
        incidents.append(
            dict(kind=kind, subject=subject, at_ms=now - first, record=loc, value=value)
        )

    for loc, row in source:
        try:
            if not isinstance(row, dict) or row.get("schema_version") != "1.0":
                raise ValueError("expected snapshot schema_version 1.0")
            now = integer(row, "timestamp_ms")
            if first is None:
                first = now
            if prev is not None:
                if now < prev:
                    raise ValueError("observer time reversed; split the capture")
                if now - prev > gap_ms:
                    flag("observer_gap", "feed", now - prev)
            prev = now
            n += 1
            present = set()
            for u in objects(row.get("uavs")):
                uid = integer(u, "uav_id")
                if uid in present:
                    raise ValueError("duplicate uav_id")
                present.add(uid)
                stamp = integer(u, "state_timestamp_ms")
                age = now - stamp
                if uid in last and stamp < last[uid]:
                    flag("source_rewind", uid, last[uid] - stamp)
                held = uid in active and stamp == last.get(uid)
                if age < 0:
                    flag("future", uid, age)
                elif age > stale_ms:
                    flag("stale", uid, age)
                if "state_age_ms" in u and integer(u, "state_age_ms") != max(0, age):
                    flag("age_mismatch", uid, u["state_age_ms"])
                vehicles[uid].append(
                    dict(t_ms=now - first, age_ms=age, held=held, record=loc, frame=n)
                )
                last[uid] = stamp
            for uid in sorted(active - present):
                flag("absent", uid, None)
            active = present
            dds = row.get("dds")
            if dds is None:
                continue
            if not isinstance(dds, dict) or type(dds.get("available")) is not bool:
                raise ValueError("invalid dds metadata")
            if not dds["available"]:
                continue
            current = (integer(dds, "domain_id"), integer(dds, "observer_id"))
            if identity is not None and identity != current:
                raise ValueError("observer or domain changed; split the capture")
            identity = current
            seen = set()
            for topic in objects(dds.get("topics")):
                name = topic.get("name")
                if not isinstance(name, str) or not name or name in seen:
                    raise ValueError("missing or duplicate topic")
                seen.add(name)
                state = topics.setdefault(name, dict(last={}, increments={}, resets=0))
                for field in COUNTERS:
                    if topic.get(field) is None:
                        continue
                    value = integer(topic, field)
                    before = state["last"].get(field)
                    if before is not None:
                        if value < before:
                            flag("counter_reset", name + "/" + field, value)
                            state["resets"] += 1
                        else:
                            delta = value - before
                            state["increments"][field] = (
                                state["increments"].get(field, 0) + delta
                            )
                            if field == "deadline_missed_total" and delta:
                                flag("deadline_missed", name, delta)
                    state["last"][field] = value
        except ValueError as exc:
            raise ValueError(f"record {loc}: {exc}") from exc
    if not n:
        raise ValueError("no snapshots")
    if not vehicles:
        raise ValueError("no vehicle observations")
    series = []
    for uid, points in sorted(vehicles.items()):
        ages = [p["age_ms"] for p in points if p["age_ms"] >= 0]
        series.append(
            dict(
                uav_id=uid,
                observations=len(points),
                held=sum(p["held"] for p in points),
                age_ms=distribution(ages),
                max_ms=max(ages, default=None),
                stale=sum(a > stale_ms for a in ages),
                points=points,
            )
        )
    return dict(
        schema="traceweave.dds/1",
        frames=n,
        span_ms=prev - first,
        stale_ms=stale_ms,
        gap_ms=gap_ms,
        vehicles=series,
        topics=topics,
        flags=dict(counts),
        incidents=incidents,
    )


def analyze_feed(path, **options):
    report = scan(frames(path), **options)
    report["record_unit"] = "frame" if Path(path).suffix.lower() == ".json" else "line"
    return report


def fixture(path):
    """Generate two sources and a subscriber with a stalled state and a gap."""
    with path.open("w", encoding="utf8") as f:
        print("Illustrative DDS snapshot feed", file=f)
        for i in range(61):
            now = 10000 + i * 100 + (400 if i >= 43 else 0)
            states = []
            for uid in (1, 2):
                age = 24 + (i * 13 + uid * 9) % 60
                if uid == 2 and 18 <= i < 25:
                    age = now - 11690
                if uid == 1 and i == 38:
                    age = -25
                states.append(
                    dict(
                        uav_id=uid,
                        state_timestamp_ms=now - age,
                        state_age_ms=max(age, 0),
                    )
                )
            topic = dict(
                name="UAV_STATE",
                samples_total=2 * i,
                deadline_missed_total=int(i >= 21),
                liveliness_changes_total=0,
            )
            print(
                json.dumps(
                    dict(
                        schema_version="1.0",
                        timestamp_ms=now,
                        uavs=states,
                        dds=dict(
                            available=True, domain_id=1, observer_id=7, topics=[topic]
                        ),
                    )
                ),
                file=f,
            )
