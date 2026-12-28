"""Standalone HTML with observation-level tooltips and no external scripts."""

from html import escape

from .dds import COUNTERS
from .report import STYLE


def chart(report, v, low, high):
    points = v["points"]
    limit = report["stale_ms"]
    span = max(report["span_ms"], 1)

    def y(age):
        return 125 - 112 * (age - low) / (high - low)

    marks = []
    last = None
    lx = 48.0
    for p in points:
        t, age = p["t_ms"], p["age_ms"]
        x = 48 + 884 * t / span
        color = "#ba4824" if age < 0 or age > limit else "#077d78"
        if (
            last
            and p["frame"] == last["frame"] + 1
            and t - last["t_ms"] <= report["gap_ms"]
        ):
            marks.append(
                f'<line x1="{lx:.2f}" x2="{x:.2f}" y1="{y(last["age_ms"]):.2f}" y2="{y(age):.2f}" stroke="{color}" stroke-width="2"/>'
            )
        label = f"{report['record_unit']} {p['record']} · +{t} ms · age {age} ms"
        marks.append(
            f'<circle cx="{x:.2f}" cy="{y(age):.2f}" r="3.8" fill="{color}"><title>{label}</title></circle>'
        )
        last = p
        lx = x
    return f"""<section><div class="line"><b>UAV {v["uav_id"]} · {v["observations"]} observations</b>
    <small>P50 {fmt(v["age_ms"]["p50"])} · P95 {fmt(v["age_ms"]["p95"])} · Peak {fmt(v["max_ms"])} ms · {v["held"]} held · {v["stale"]} stale</small></div>
    <svg role="img" aria-label="State age over elapsed time for UAV {v["uav_id"]}" viewBox="0 0 960 152" width="100%">
    <path d="M48 13V125H932" stroke="#bcccd6" fill="none"/>
    <path d="M48 {y(limit)} H932" stroke="#c15c36" stroke-dasharray="5 5"/>
    <g font-size="12" fill="#506875"><text x="42" text-anchor="end" y="{y(limit) + 4}">{limit}</text>
    <text x="48" y="144">0 s</text><text x="932" y="144" text-anchor="end">{report["span_ms"] / 1000:g} s</text></g>
    {"".join(marks)}</svg></section>"""


def fmt(v):
    return "—" if v is None else escape(str(v))


def table(columns, rows):
    head = "".join(f"<th>{k}</th>" for k in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{fmt(c)}</td>" for c in row) + "</tr>" for row in rows
    )
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render_dds(r):
    low = min(0, min(p["age_ms"] for v in r["vehicles"] for p in v["points"]))
    high = max(1, r["stale_ms"], max(v["max_ms"] or 0 for v in r["vehicles"]))
    panels = "".join(chart(r, v, low, high) for v in r["vehicles"])
    topics = (
        table(
            [
                "Topic",
                "Δ samples",
                "Δ deadline misses",
                "Δ liveliness changes",
                "Resets",
            ],
            [
                [name, *[row["increments"].get(k) for k in COUNTERS], row["resets"]]
                for name, row in sorted(r["topics"].items())
            ],
        )
        if r["topics"]
        else "No topic counters available."
    )
    unit = r["record_unit"]
    alerts = (
        table(
            ["Flag", "Subject", "Elapsed ms", unit.title(), "Value"],
            [
                [a[k] for k in ("kind", "subject", "at_ms", "record", "value")]
                for a in r["incidents"][:200]
            ],
        )
        if r["incidents"]
        else "No flags."
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TraceWeave | DDS snapshot health</title><style>{STYLE}
    section{{margin:12px 0;background:white;border-radius:8px;padding:14px 18px}}
    circle:hover{{stroke:#0c2845;stroke-width:3}}svg{{display:block;margin-top:9px}}
    </style><header><h1>TraceWeave</h1><small>DDS / SNAPSHOT HEALTH</small></header>
    <p><strong>{r["frames"]} frames</strong> &nbsp; · &nbsp; {r["span_ms"] / 1000:g} seconds &nbsp; · &nbsp; {len(r["incidents"])} flags</p>
    <h2>State age · milliseconds</h2>
    <p class="note">Observer time minus state time. Dashed line at {r["stale_ms"]} ms. Hover for evidence. Gaps above {r["gap_ms"]} ms break the line. Future samples are excluded from percentiles.</p>
    {panels}<h2>Observed counter increases</h2>{topics}
    <p class="note">The first reading sets the baseline. Decreasing counters restart it. A dash means insufficient observations.</p>
    <h2>Incidents · first 200</h2>{alerts}<p class="note">See report.json for all observations. These are sampled states. Clock offsets and polling affect age. No packet loss or end-to-end delay is inferred.</p></html>"""
