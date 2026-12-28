import json

import pytest

from traceweave.cli import main
from traceweave.dds import analyze_feed, scan
from traceweave.dds_report import render_dds


def frame(now, stamp, samples=1, deadline=0):
    topic = dict(name="A<&", samples_total=samples, deadline_missed_total=deadline)
    uavs = [] if stamp is None else [dict(uav_id=1, state_timestamp_ms=stamp)]
    return dict(
        schema_version="1.0",
        timestamp_ms=now,
        uavs=uavs,
        dds=dict(available=True, domain_id=7, observer_id=1, topics=[topic]),
    )


def test_records_and_counter_baselines(tmp_path):
    data = [
        frame(101, 100, 20, 7),
        frame(201, 100, 24, 8),
        frame(301, 299, 2, 0),
        frame(401, 400, 9, 1),
    ]
    p = tmp_path / "feed.log"
    p.write_text("banner\n" + "\n".join(map(json.dumps, data)))
    r = analyze_feed(p, stale_ms=100)
    assert r["incidents"][0]["record"] == 3
    assert r["topics"]["A<&"]["increments"] == dict(
        samples_total=11, deadline_missed_total=2
    )
    assert r["flags"] == {"counter_reset": 2, "deadline_missed": 2, "stale": 1}
    assert r["vehicles"][0]["held"] == 1
    assert "A&lt;&amp;" in render_dds(r)
    assert r["vehicles"][0]["age_ms"]["p95"] == 101


def test_recording(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(
        json.dumps(
            dict(
                format="dds-dashboard-recording/1",
                frames=[frame(10, 10), frame(510, 10)],
            )
        )
    )
    assert (
        main(
            [
                "dds",
                "--input",
                str(p),
                "--out",
                str(tmp_path),
                "--fail-on",
                "observer_gap",
            ]
        )
        == 1
    )
    r = json.loads((tmp_path / "report.json").read_text())
    assert r["record_unit"] == "frame" and r["incidents"][0]["record"] == 2
    assert r["vehicles"][0]["max_ms"] == 500


def test_future_rewind_absent_and_boundary():
    r = scan(
        enumerate([frame(100, 101), frame(400, None), frame(401, 100)], 1), stale_ms=301
    )
    assert r["flags"] == {"future": 1, "absent": 1, "source_rewind": 1}
    assert r["vehicles"][0]["age_ms"]["n"] == 1


def test_session_and_clock_guards():
    a = frame(1, 0)
    b = frame(2, 1)
    b["dds"]["domain_id"] = 8
    with pytest.raises(ValueError, match="domain"):
        scan(enumerate([a, b]))
    with pytest.raises(ValueError, match="time reversed"):
        scan(enumerate([b, a]))


@pytest.mark.parametrize(
    "invalid", [{}, dict(uavs="bad"), dict(timestamp_ms=True), dict(dds=1)]
)
def test_schema(invalid):
    row = frame(1, 1)
    if not invalid:
        row.pop("schema_version")
    row.update(invalid)
    with pytest.raises(ValueError, match="record 3"):
        scan([(3, row)])


def test_no_data_or_corrupt(tmp_path):
    p = tmp_path / "bad.log"
    for src in ("hello", "{}\n", "intro\n{bad"):
        p.write_text(src)
        assert main(["dds", "--input", str(p), "--out", str(tmp_path)]) == 2


def test_demo(tmp_path):
    assert main(["dds", "--demo", "--out", str(tmp_path), "--fail-on", "stale"]) == 1
    r = json.loads((tmp_path / "report.json").read_text())
    assert r["flags"] == dict(stale=5, deadline_missed=1, future=1, observer_gap=1)


def test_cannot_overwrite_capture(tmp_path):
    p = tmp_path / "report.json"
    p.write_text("sentinel")
    assert main(["dds", "--input", str(p), "--out", str(tmp_path)]) == 2
    assert p.read_text() == "sentinel"
