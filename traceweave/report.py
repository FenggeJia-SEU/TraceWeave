"""Offline drill-down report. Untrusted fields only enter escaped HTML text."""

from html import escape

STYLE = """
*{box-sizing:border-box}body{background:#eff4f7;font:15px/1.5 system-ui;color:#123548;margin:auto;max-width:1220px;padding:32px 5% 60px}
header,.line,.tools{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}
h1{font-size:34px;letter-spacing:-1.6px;margin:0}header{border-bottom:2px solid #174056;padding-bottom:12px}
h2{font-size:19px;margin:20px 0 8px}small,.note{color:#49677a;font-size:13px}strong{font-size:24px}b{overflow-wrap:anywhere}
.scroll{overflow:auto}table{background:white;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:9px 12px;white-space:nowrap;border-bottom:1px solid #e2eaf1}
td:first-child,th:first-child{text-align:left}th{background:#14384e;color:white;font-weight:500}
details{background:white;border-radius:8px;margin:9px 0;padding:12px 16px;border:1px solid #d6e2eb}
summary{cursor:pointer}summary::marker{color:#167d86}.strip{display:flex;max-width:100%;background:#edf3f6;height:12px;border-radius:3px;overflow:hidden;margin:10px 0 6px}
.send{background:#2878bd}.wait{background:#ea9c36}.proc{background:#008772}
.legend i{display:inline-block;height:10px;width:10px;margin-right:5px;border-radius:2px}
.legend{font-size:13px;display:flex;flex-wrap:wrap;gap:16px}.flag{font-size:13px;overflow-wrap:anywhere;color:#a23b16;font-weight:600}
input[type=search]{width:270px}input{font:inherit;max-width:100%;padding:7px 12px;border:1px solid #9ab3c0;border-radius:5px}label{font-size:14px}
.tools{margin:12px 0}.note{overflow-wrap:anywhere}code{font-size:13px}
@media(max-width:680px){body{padding:14px}.tools{display:block}input[type=search]{width:100%;margin:6px 0}h1{font-size:28px}details{padding:10px}}
"""
SCRIPT = """
const query=document.querySelector('#query'), flagged=document.querySelector('#flagged');
function filter(){
  let n=0;
  for(const row of document.querySelectorAll('details')){
    row.hidden=(flagged.checked && row.dataset.flagged==='0') ||
      !row.textContent.toLowerCase().includes(query.value.trim().toLowerCase());
    if(!row.hidden)n++;
  }
  document.querySelector('#shown').textContent=n+' shown';
}
query.addEventListener('input',filter);flagged.addEventListener('change',filter);filter();
"""


def esc(s):
    return escape(str(s))


def ms(t):
    return "—" if t is None else f"{t / 1000:.3f}"


def route(r):
    return f"{esc(r['session'])} / {esc(r['source'])} → {esc(r['target'])}"


def detail(r, scale):
    d = r["durations_us"]
    flags = " · ".join(r["flags"])
    events = "".join(
        f"<tr><td>{esc(e['stage'])}</td><td>{esc(e['device'])}</td><td>{e['raw_us']}</td><td>{esc(e['origin'])}</td></tr>"
        for e in r["events"]
    )
    labels = []
    bars = []
    for k, css in [("transport", "send"), ("queue", "wait"), ("processing", "proc")]:
        labels.append(f'<span><i class="{css}"></i>{k} {ms(d[k])}</span>')
        if d[k] is not None:
            bars.append(
                f'<span class="{css}" style="width:{100 * d[k] / scale:.5f}%"></span>'
            )
    bound = r["uncertainty_us"]
    note = (
        f"Cross-device uncertainty ±{bound} µs"
        if bound is not None
        else "Unaligned clocks"
    )
    if len(bars) != 3:
        bars = []
    return f"""<details data-flagged="{int(bool(flags))}"><summary><b>{route(r)} · #{r["seq"]}</b> &nbsp;
    <span class="flag">{esc(flags)}</span> &nbsp; {ms(d["total"])} ms
    <div class="strip">{"".join(bars)}</div><div class="legend">{"".join(labels)}</div></summary>
    <p class="note">{note} · Recorded source timestamps before correction</p>
    <div class="scroll"><table><thead><tr><th>Stage</th><th>Clock</th><th>Raw µs</th><th>File and line</th></tr></thead><tbody>{events}</tbody></table></div></details>"""


def render(report, limit=250):
    traces = report["traces"]
    rows = []
    for r in report["routes"]:
        s = r["statistics_us"]
        cols = [
            s["total"]["n"],
            *(ms(s["total"][p]) for p in ("p50", "p95", "p99")),
            *(ms(s[k]["p95"]) for k in ("transport", "queue", "processing")),
        ]
        rows.append(
            f"<tr><td>{route(r)}</td>"
            + "".join(f"<td>{v}</td>" for v in cols)
            + "</tr>"
        )
    selected = sorted(
        traces, key=lambda r: (not r["flags"], -(r["durations_us"]["total"] or 0))
    )[:limit]
    scale = max(
        1,
        max(
            sum(v or 0 for k, v in r["durations_us"].items() if k != "total")
            for r in selected
        ),
    )
    flagged = sum(bool(t["flags"]) for t in traces)
    budget = ms(report["budget_us"])
    flags = " &nbsp; · &nbsp; ".join(
        esc(k) + " × " + str(v) for k, v in report["flags"].items()
    )
    offsets = " &nbsp; · &nbsp; ".join(
        f"{esc(dev)} {meta['offset_us']:+} µs (±{meta['uncertainty_us']})"
        for dev, meta in report["clocks"].items()
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TraceWeave | Timing report</title><style>{STYLE}</style><header><h1>TraceWeave</h1><small>MESSAGE TIMING &nbsp; / &nbsp; {esc(report["clock_policy"])} &nbsp; / &nbsp; Budget {budget} ms</small></header>
    <p><strong>{len(traces)} traces</strong> &nbsp; · &nbsp; {report["event_count"]} events &nbsp; · &nbsp; {flagged} flagged</p>
    <div class="scroll"><table><thead><tr><th>Route</th><th>Timed</th><th>P50</th><th>P95</th><th>P99</th><th>Transit P95</th><th>Queue P95</th><th>Work P95</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
    <p class="note">Milliseconds · Nearest-rank percentiles per interval · Timed counts valid send-to-finish pairs.</p>
    <p class="note">{offsets}</p><p class="flag">{flags}</p>
    <h2>Message timelines</h2><div class="tools"><input aria-label="Search traces" id="query" type="search" placeholder="Device, flag, file or #seq"><label><input id="flagged" type="checkbox"> Flagged only</label><small id="shown"></small></div>
    <div class="note">First {len(selected)} of {len(traces)} · Flagged first, then slowest · Bar scale 0–{ms(scale)} ms · Select a row for evidence.</div>
    {"".join(detail(r, scale) for r in selected)}<script>{SCRIPT}</script></html>"""
