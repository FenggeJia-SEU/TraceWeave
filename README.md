# TraceWeave

[![CI](https://github.com/FenggeJia-SEU/TraceWeave/actions/workflows/ci.yml/badge.svg)](https://github.com/FenggeJia-SEU/TraceWeave/actions/workflows/ci.yml) · [中文说明](README.zh-CN.md) · [C++17 example](examples/emit.cpp)

**Did the message arrive late, or did the receiver start work late?** Join device logs by message ID, break down end-to-end latency, and click through to the original CSV lines. Python 3.10+ with no runtime dependencies. Optional C++17 instrumentation.

In this synthetic three-device run, message 19 to `uav-03` took 42.3 ms. Transit took 3 ms, the receiver waited 36 ms before starting, and work took 3.3 ms. Check the receiver queue first.

![Offline timing report with message 19 expanded](docs/demo.png)

## New in 0.2 · Diagnose DDS snapshot health

Have a visualizer log instead of four-stage message events? Inspect state age, stale observations, observer gaps and topic counters directly. This reader supports the [multi-UAV project's](https://github.com/FenggeJia-SEU/multi-uav-dds-avoidance) ZRDDS feed and dashboard recordings. It was checked against 566 captured simulation frames.

```sh
python -m pip install .
traceweave dds --demo
traceweave dds --input feed.log --out out/feed --stale-ms 250 --fail-on stale
```

The demo creates `out/dds/report.html`. The last command uses your own capture. [Schema, evidence rules and validation results](docs/dds.md) · [Download the synthetic report](https://github.com/FenggeJia-SEU/TraceWeave/releases/download/v0.2.0/TraceWeave-dds.html)

![Held states, a future timestamp and a polling gap in the synthetic demo](docs/dds.png)

## Reproduce the message timing incident

```sh
python -m pip install .
traceweave demo --out out
```

Open `out/report.html`, filter for `uav-03` and expand a row. The demo writes 478 events across four CSV files, with a separate clock calibration file. Expect **120 traces, four over budget, one reordered receive, one duplicate start, and one send with no downstream observations**. A missing record alone cannot establish packet loss.

```sh
traceweave analyze out/sample/base.csv out/sample/uav-01.csv \
  out/sample/uav-02.csv out/sample/uav-03.csv \
  --sync out/sample/sync.csv --reference base --budget-us 25000 \
  --fail-on over_budget --out out/check
```

This check returns 1 after writing both reports. Repeat `--fail-on` for more rules, e.g. `missing`, `duplicate:start`, `clock_unknown`, `negative`, `budget_uncertain`, `out_of_order`. Exit 0 means no selected rule fired. Exit 2 signals invalid input or an unevaluable budget gate. Budget rules apply to measurable send/finish pairs. Add `--fail-on missing` to require complete instrumentation.

## Instrument an application

Emit UTF-8 CSV with the exact header shown. Logs can be split by device and may arrive in arbitrary file order.

```csv
session,source,target,seq,stage,time_us
trial-1,host,robot,7,send,1000
trial-1,host,robot,7,receive,1400
trial-1,host,robot,7,start,1450
trial-1,host,robot,7,finish,2000
```

Use a unique session per run, stream and sequence reset. A trace key is the tuple (session, source, target, unsigned sequence number). Record one send per intended target for fan-out. Send uses the source clock. Receive, start and finish use the target clock. Timestamps are signed 64-bit integer microseconds. The [header-only writer](include/traceweave.hpp) accepts explicit timestamps or samples the system clock. Use a single writer for each output stream. It does synchronous I/O, so buffer outside time-critical paths.

```sh
g++ -std=c++17 -pthread examples/emit.cpp -o emit
./emit > example.csv
traceweave analyze example.csv --assume-synced
```

The example uses a shared time base and quotes a device name containing commas. For existing middleware, export these four application events with the same ID. No DDS runtime or packet capture is required.

## Clock policy

By default only intervals on the same clock are timed. Supply `--assume-synced` solely for trusted shared clocks. Otherwise provide `--sync` and `--reference` with exchanges in microseconds.

```csv
device,t1,t2,t3,t4
robot,0,12,14,6
```

The reference sends at t1, the device receives at t2, replies at t3, and the reference receives at t4. TraceWeave selects the lowest round-trip delay per device, subtracts the estimated device offset `floor(((t2−t1)+(t3−t4))/2)`, and reports half the residual round trip rounded up as uncertainty. The example gives +10 µs with ±2 µs uncertainty.

This bound assumes constant clock offsets, accurate timestamps and nonnegative path delays. Split captures around drift or clock jumps. Cross-device bounds sum both uncertainties. A trace is over budget only when its lower bound exceeds the threshold. An interval straddling the threshold gets `budget_uncertain`. Percentiles use point estimates.

## Reading the results

- `report.json` includes every trace, raw evidence, corrected times where calibrated, stage durations, flags and nearest-rank P50/P95/P99 per route with per-interval counts. Missing, duplicate or negative endpoints invalidate affected intervals. Independent intervals remain usable.
- A receive is out of order when a strictly earlier receive on the same route and session had a higher sequence. Equal timestamps impose no order. Duplicate receives are excluded from ordering.
- `report.html` embeds up to `--limit 250` traces, flagged first then slowest. The search box operates on that subset. Bars share a scale and are omitted for incomplete breakdowns. Reports retain device names and file basenames.
- This is an offline analyzer for instrumented, single-hop messages. Transport includes application and middleware overhead. It does not infer network-only delay, track clock drift, decode vendor logs directly or control hardware.

## Verification

```sh
python -m pip install ".[test]"
python -m pytest -q
python benchmark.py
```

The benchmark generates 100,000 events and checks 25,000 trace totals over three runs. The join holds all events in memory. Sorting dominates at O(n log n). For bug reports, attach a small synthetic CSV and your clock options. MIT.
