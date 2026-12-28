import argparse
import csv
import json
import sys
from pathlib import Path

from .core import (
    HEADER,
    INTERVALS,
    STAGES,
    SYNC,
    analyze,
    estimate_offsets,
    read_events,
)
from .dds import FLAGS, analyze_feed, fixture
from .dds_report import render_dds
from .report import render


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    sync = folder / "sync.csv"
    paths = [
        folder / (name + ".csv") for name in ["base", "uav-01", "uav-02", "uav-03"]
    ]
    streams = [[] for _ in paths]
    with sync.open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(SYNC)
        for k, offset in enumerate([32000, -8000, 15700], 1):
            device = f"uav-{k:02d}"
            writer.writerow([device, 0, offset + 150, offset + 250, 400])
            for i in range(1, 41):
                t = i * 20000
                receive = t + offset + 1000 + k * 500 + i % 7 * 100
                if k == 1 and i == 15:
                    receive += 30000
                start = receive + (36000 if k == 3 and i in (9, 19, 29) else 600)
                finish = start + 2500 + i % 5 * 200
                for stage, tick in zip(STAGES, [t, receive, start, finish]):
                    if k == 2 and i == 7 and stage != "send":
                        continue
                    target = streams[0 if stage == "send" else k]
                    target.append(["bench", "base", device, i, stage, tick])
                    if k == 2 and i == 22 and stage == "start":
                        target.append(target[-1])
    for path, records in zip(paths, streams):
        with path.open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
            writer.writerows(sorted(records, key=lambda r: r[-1]))
    return paths, estimate_offsets(sync, "base")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="traceweave",
        description="Join application event logs into per-message timelines.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    dds = sub.add_parser(
        "dds", help="inspect sampled ZRDDS feed logs or dashboard recordings"
    )
    origin = dds.add_mutually_exclusive_group(required=True)
    origin.add_argument("--input", type=Path)
    origin.add_argument("--demo", action="store_true")
    dds.add_argument("--out", type=Path, default=Path("out/dds"))
    dds.add_argument("--stale-ms", type=int, default=250)
    dds.add_argument("--gap-ms", type=int, default=300)
    dds.add_argument("--fail-on", choices=FLAGS, action="append", default=[])
    demo = sub.add_parser("demo", help="reproduce a synthetic three-device scenario")
    scan = sub.add_parser("analyze", help="analyze one or more CSV files")
    scan.add_argument("files", nargs="+", type=Path)
    clock = scan.add_mutually_exclusive_group()
    clock.add_argument("--sync", type=Path, help="CSV of four-timestamp exchanges")
    clock.add_argument(
        "--assume-synced",
        action="store_true",
        help="enable cross-device intervals on a shared clock",
    )
    scan.add_argument("--reference", help="reference clock name for --sync")
    for p in [scan, demo]:
        p.add_argument("--out", type=Path, default=Path("out"))
        p.add_argument("--budget-us", type=int, default=25000 if p is demo else None)
        p.add_argument(
            "--fail-on",
            action="append",
            default=[],
            metavar="FLAG",
            help="return 1 for this flag, e.g. over_budget or missing",
        )
        p.add_argument(
            "--limit", type=int, default=250, help="max traces embedded in HTML"
        )
    args = ap.parse_args(argv)
    if args.cmd == "dds":
        try:
            args.out.mkdir(exist_ok=True, parents=True)
            path = args.input
            if args.demo:
                path = args.out / "sample.log"
                fixture(path)
            if path.resolve() in [
                (args.out / n).resolve() for n in ("report.json", "report.html")
            ]:
                raise ValueError(
                    "choose a different output directory to protect the input"
                )
            result = analyze_feed(path, stale_ms=args.stale_ms, gap_ms=args.gap_ms)
            (args.out / "report.html").write_text(render_dds(result), encoding="utf8")
            (args.out / "report.json").write_text(
                json.dumps(result, allow_nan=False), encoding="utf8"
            )
            print(
                f"{result['frames']} frames / {len(result['vehicles'])} vehicles / {result['flags']}"
            )
            return int(any(f in result["flags"] for f in args.fail_on))
        except (ValueError, OSError) as exc:
            print(f"traceweave: {exc}", file=sys.stderr)
            return 2
    allowed = {
        "missing",
        "duplicate",
        "negative",
        "clock_unknown",
        "out_of_order",
        "over_budget",
        "budget_uncertain",
    }
    allowed.update(
        f"{kind}:{stage}" for kind in ("missing", "duplicate") for stage in STAGES
    )
    allowed.update(f"negative:{key}" for key in INTERVALS)
    if set(args.fail_on) - allowed:
        ap.error("unknown --fail-on flag")
    if args.budget_us is None and {"over_budget", "budget_uncertain"}.intersection(
        args.fail_on
    ):
        ap.error("budget checks require --budget-us")
    if args.limit < 1:
        ap.error("limit must be positive")
    if args.cmd == "analyze" and bool(args.sync) != bool(args.reference):
        ap.error("--sync and --reference must be used together")
    try:
        if args.cmd == "demo":
            files, clocks = generate(args.out / "sample")
        else:
            files = args.files
            clocks = estimate_offsets(args.sync, args.reference) if args.sync else None
        result = analyze(
            read_events(files),
            clocks=clocks,
            assume_synced=getattr(args, "assume_synced", False),
            budget_us=args.budget_us,
        )
        args.out.mkdir(exist_ok=True, parents=True)
        with (args.out / "report.json").open("w", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False)
        (args.out / "report.html").write_text(
            render(result, args.limit), encoding="utf8"
        )
        print(
            f"{result['event_count']} events / {result['trace_count']} traces / {args.out / 'report.html'}"
        )
        for flag, count in result["flags"].items():
            print(f"{flag}: {count}")
        if {"over_budget", "budget_uncertain"}.intersection(args.fail_on) and not all(
            r["durations_us"]["total"] is not None
            for r in result["traces"]
            if "missing:send" not in r["flags"] and "missing:finish" not in r["flags"]
        ):
            print("Cannot evaluate one or more send/finish pairs", file=sys.stderr)
            return 2
        if {"over_budget", "budget_uncertain"}.intersection(args.fail_on) and not any(
            r["durations_us"]["total"] is not None for r in result["traces"]
        ):
            print("No timed messages for budget gate", file=sys.stderr)
            return 2
        return int(
            any(
                f == rule or f.startswith(rule + ":")
                for f in result["flags"]
                for rule in args.fail_on
            )
        )
    except (ValueError, OSError, csv.Error) as exc:
        print(f"traceweave: {exc}", file=sys.stderr)
        return 2
