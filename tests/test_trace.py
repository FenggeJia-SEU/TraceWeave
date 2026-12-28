import json

import pytest

from traceweave import Event, analyze, estimate_offsets, read_events
from traceweave.cli import main
from traceweave.core import STAGES, distribution
from traceweave.report import render


def chain(seq=1, times=(0, 20, 50, 100), session="test", target="b"):
    return [Event(session, "a", target, seq, k, t) for k, t in zip(STAGES, times)]


def trace(events, **kwargs):
    return analyze(events, **kwargs)["traces"][0]


def test_unknown_clocks_keep_local():
    t = trace(chain())
    assert t["flags"] == ["clock_unknown"]
    assert t["durations_us"] == {
        "transport": None,
        "queue": 30,
        "processing": 50,
        "total": None,
    }


def test_same_device():
    t = trace(chain(target="a"), budget_us=100)
    assert not t["flags"]
    assert t["durations_us"]["total"] == 100


def test_namespacing():
    report = analyze(chain() + chain(session="again") + chain(target="c"))
    assert report["trace_count"] == 3


def test_interleaved_and_equal_receives():
    rows = chain(1, (0, 30, 31, 32)) + chain(2) + chain(3)
    a = analyze(rows)
    assert a == analyze(reversed(rows))
    assert a["flags"]["out_of_order"] == 1
    assert "out_of_order" in a["traces"][0]["flags"]


def test_min_rtt_and_budget(tmp_path):
    sync = tmp_path / "sync.csv"
    sync.write_text("device,t1,t2,t3,t4\nb,0,80,100,100\nb,0,12,14,6\n")
    clocks = estimate_offsets(sync, "a")
    assert clocks["b"] == dict(rtt_us=4, offset_us=10, uncertainty_us=2)
    r = trace(chain(), clocks=clocks, budget_us=90)
    assert r["durations_us"]["transport"] == 10
    assert r["flags"] == ["budget_uncertain"]
    assert trace(chain(), clocks=clocks, budget_us=87)["flags"] == ["over_budget"]
    assert trace(chain(), clocks=clocks, budget_us=92)["flags"] == []


@pytest.mark.parametrize("ticks", ["0,1,10,3", "0,2,1,3", "3,1,2,0", "1,2,3,x"])
def test_bad_sync(tmp_path, ticks):
    p = tmp_path / "bad.csv"
    p.write_text("device,t1,t2,t3,t4\nb," + ticks + "\n")
    with pytest.raises(ValueError, match="bad.csv:2"):
        estimate_offsets(p, "a")


def test_duplicate_excludes_only_affected_metrics():
    rows = chain()
    r = trace(rows + [rows[1]], assume_synced=True)
    assert r["durations_us"] == dict(
        transport=None, queue=None, processing=50, total=100
    )
    assert r["flags"] == ["duplicate:receive"]
    assert len(r["events"]) == 5


def test_negative_and_missing():
    r = trace(chain(times=(50, 10, 12)), assume_synced=True)
    assert r["durations_us"]["transport"] is None
    assert set(r["flags"]) == {"negative:transport", "missing:finish"}


def test_percentiles():
    assert distribution(range(1, 101)) == dict(n=100, p50=50, p95=95, p99=99)
    assert distribution([])["p99"] is None
    assert distribution([7])["p95"] == 7


def test_header_and_invalid_stage(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text("wrong header\n")
    with pytest.raises(ValueError):
        list(read_events([p]))
    p.write_text("session,source,target,seq,stage,time_us\nx,a,b,2,drop,0\n")
    with pytest.raises(ValueError, match="events.csv:2"):
        list(read_events([p]))


def test_escape_and_quotes(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text(
        'session,source,target,seq,stage,time_us\n<script>,a,"node,""B""",7,send,1\n'
    )
    r = analyze(read_events([p]))
    assert r["traces"][0]["target"] == 'node,"B"'
    assert "&lt;script&gt;" in render(r)


def test_demo(tmp_path):
    assert main(["demo", "--out", str(tmp_path), "--fail-on", "missing"]) == 1
    report = json.loads((tmp_path / "report.json").read_text())
    assert (report["event_count"], report["trace_count"]) == (478, 120)
    assert report["flags"]["over_budget"] == 4
    assert report["routes"][2]["statistics_us"]["queue"]["p95"] == 36000
    files = [
        str(p) for p in (tmp_path / "sample").glob("*.csv") if p.name != "sync.csv"
    ]
    args = [
        "analyze",
        *files,
        "--out",
        str(tmp_path),
        "--budget-us",
        "25000",
        "--fail-on",
        "over_budget",
    ]
    assert main(args) == 2
    assert (
        main(
            args + ["--sync", str(tmp_path / "sample/sync.csv"), "--reference", "base"]
        )
        == 1
    )


def test_invalid_gate():
    with pytest.raises(SystemExit):
        main(["demo", "--fail-on", "typo"])


def test_empty():
    with pytest.raises(ValueError):
        analyze([])
