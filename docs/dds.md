# Reading DDS snapshot logs

The [multi-UAV visualization feed](https://github.com/FenggeJia-SEU/multi-uav-dds-avoidance/blob/main/apps/visualization_dds_feed.cpp) emits a series of latest-known states. A state can be repeated across polls, and multiple publications may occur between snapshots. Reconstructing a send/receive trace from these records would invent evidence. This adapter answers a different question. How old was each displayed state at the time of observation?

## Supported formats

- A UTF-8 `feed.log` or JSONL file. The reader ignores lines that do not begin with a JSON object after leading whitespace, such as vendor banners. Lines starting with `{` must parse. Evidence uses physical line numbers.
- A `.json` [dashboard recording](https://github.com/FenggeJia-SEU/multi-uav-dds-avoidance/blob/main/visualization/dashboard/src/data/recording.ts) with `format` set to `dds-dashboard-recording/1` and a `frames` array. Evidence uses one-based frame indices. The adapter checks the fields it consumes, not the full dashboard schema.

Minimal JSONL example with a held state on the second poll.

```json
{"schema_version":"1.0","timestamp_ms":1000,"uavs":[{"uav_id":1,"state_timestamp_ms":920}]}
{"schema_version":"1.0","timestamp_ms":1200,"uavs":[{"uav_id":1,"state_timestamp_ms":920}]}
```

```sh
traceweave dds --input feed.log --out out/feed --stale-ms 250 --gap-ms 300 --fail-on stale
```

The example returns 1 because age reaches 280 ms. Without a selected failure rule the same capture returns 0. Invalid inputs return 2. Repeat `--fail-on` for additional rules. Split sessions when the observer, domain or time base changes.

| Flag | Evidence and units |
|---|---|
| stale | Observed age strictly greater than the threshold in ms |
| held (summary only) | Identical state timestamp in consecutive observed frames |
| absent | Vehicle present in one snapshot, absent in the next |
| future / source_rewind | Negative age or decreasing source time, in ms |
| age_mismatch | Provided age differs from the calculated age clamped at zero |
| observer_gap | Time between polls exceeds the configured gap in ms |
| counter_reset | Cumulative topic counter decreased, so a new baseline begins |
| deadline_missed | Positive increase in the deadline counter, with delta as the value |

Topic increments exclude the first observation and any decrease. Each decrease starts a new baseline. Multiple misses in one poll yield one flag with the observed delta. Each vehicle's P50/P95/P99 weights snapshots equally, including held states and excluding future ones. Ages depend on clock offset and polling as well as transport. An empty vehicle list throughout the file is treated as insufficient evidence.

The chart uses a shared scale and breaks at missing frames and observer gaps. Hover over a point for the input line or frame. The incident table shows the first 200 flags. Full per-observation results are in `report.json`. Output excludes positions and absolute wall-clock timestamps, but preserves identifiers and topic names. Memory and HTML size grow with the observation count.

## Integration check on recorded ZRDDS simulation runs

Three locally captured runs of the multi-UAV algorithm simulator, two sources each. Default 250 ms age and 300 ms polling thresholds. No raw logs, paths, coordinates or device identifiers are included here.

| Run | Frames | Observations A / B | P95 age A / B (ms) | Max age A / B (ms) | Held A / B | Δ UAV_STATE samples |
|---|---:|---:|---:|---:|---:|---:|
| A | 186 | 177 / 168 | 108 / 109 | 110 / 111 | 0 / 1 | 365 |
| B | 188 | 178 / 168 | 109 / 109 | 111 / 111 | 0 / 0 | 366 |
| C | 192 | 182 / 171 | 109 / 109 | 110 / 110 | 1 / 1 | 369 |

None exceeded the configured thresholds. This establishes compatibility with captured simulator output, not a network guarantee or a flight result. The three original captures are private. The independent `--demo` fixture demonstrates five stale observations, a missed deadline, a future timestamp and a polling gap. It is deterministic and covered by CI.
