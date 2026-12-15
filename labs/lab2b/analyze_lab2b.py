#!/usr/bin/env python3
"""Lab 2b analysis: recompute summary statistics from raw dashboard snapshots.

Usage (from labs/lab2b):
    python3 analyze_lab2b.py                      # analyses every CSV in data/
    python3 analyze_lab2b.py data/some_run.jsonl  # one file

Inputs: raw high_load_metrics snapshots, either .jsonl (data/high_load_metrics.jsonl
copied out of the lab before it is deleted) or the dashboard CSV download
(lab2b_high_load_metrics_<run_id>.csv). Outputs: summary_table.csv and charts/*.png.
Charts need matplotlib; statistics do not.
"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).parent
METRICS = [
    "generator_events_per_sec", "detector_events_per_sec", "orchestrator_alerts_per_sec",
    "detector_utilization_pct", "orchestrator_utilization_pct",
    "ingress_backlog_estimate", "alert_backlog_estimate",
    "detector_queue_wait_ms", "detector_processing_ms",
    "orchestrator_queue_wait_ms", "orchestrator_processing_ms", "e2e_latency_ms",
]


def load(path: Path) -> list[dict]:
    if path.suffix == ".jsonl":
        rows = [json.loads(line) for line in path.open() if line.strip()]
    else:
        rows = list(csv.DictReader(path.open()))
    for r in rows:
        for k in METRICS + ["snapshot_seq", "total_generated", "total_detected", "total_orchestrated"]:
            if k in r and r[k] != "":
                r[k] = float(r[k])
    return rows


def pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def summarise(rows: list[dict]) -> dict:
    out = {"snapshots": len(rows)}
    for k in METRICS:
        v = [r[k] for r in rows if k in r]
        if k == "generator_events_per_sec":  # 0 until the generator writes run_stats.json
            v = [x for x in v if x > 0] or [0.0]
        out[k + "_mean"] = round(st.mean(v), 2)
        out[k + "_p95"] = round(pct(v, 0.95), 2)
        out[k + "_max"] = round(max(v), 2)
    last = rows[-1]
    out.update({k: last[k] for k in ("total_generated", "total_detected", "total_orchestrated")})
    return out


def charts(rows: list[dict], tag: str) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping charts (pip install matplotlib)")
        return
    out = HERE / "charts"
    out.mkdir(exist_ok=True)
    x = [r["snapshot_seq"] for r in rows]

    fig, ax = plt.subplots(figsize=(9, 4))
    for k in ("generator_events_per_sec", "detector_events_per_sec", "orchestrator_alerts_per_sec"):
        ax.plot(x, [r[k] for r in rows], label=k.replace("_per_sec", "/s"), lw=1)
    ax.set(title=f"Throughput over time ({tag})", xlabel="snapshot #", ylabel="events or alerts / s")
    ax.legend(); fig.tight_layout(); fig.savefig(out / f"{tag}_throughput.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(x, [r["ingress_backlog_estimate"] for r in rows], label="ingress backlog (est.)", lw=1)
    ax.plot(x, [r["alert_backlog_estimate"] for r in rows], label="alert backlog (est.)", lw=1)
    ax.set(title=f"Backlog estimate over time ({tag})", xlabel="snapshot #", ylabel="events")
    ax.legend(); fig.tight_layout(); fig.savefig(out / f"{tag}_backlog.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4))
    ax.stackplot(
        x,
        [r["detector_queue_wait_ms"] for r in rows], [r["detector_processing_ms"] for r in rows],
        [r["orchestrator_queue_wait_ms"] for r in rows], [r["orchestrator_processing_ms"] for r in rows],
        labels=["detector queue wait", "detector processing", "orchestrator queue wait", "orchestrator processing"],
    )
    ax.set(title=f"Latency decomposition ({tag})", xlabel="snapshot #", ylabel="ms")
    ax.legend(loc="upper right"); fig.tight_layout(); fig.savefig(out / f"{tag}_latency.png", dpi=150); plt.close(fig)


def main() -> None:
    files = [Path(a) for a in sys.argv[1:]] or sorted((HERE / "data").glob("*.csv"))
    if not files:
        sys.exit("no input files in data/")
    table = []
    for f in files:
        rows = load(f)
        # a run_id can contain stale snapshots from the previous profile: keep the dominant profile only
        profiles = {}
        for r in rows:
            profiles[r["profile"]] = profiles.get(r["profile"], 0) + 1
        known = {k: v for k, v in profiles.items() if k != "unknown"}
        main_profile = max(known, key=known.get)
        # 'unknown' = snapshots written before the generator created run_stats.json (real events, kept);
        # a different *known* profile under the same run_id is stale state from a previous run (dropped)
        clean = [r for r in rows if r["profile"] in (main_profile, "unknown")]
        print(f"{f.name}: {len(rows)} snapshots, profiles={profiles}, using '{main_profile}' ({len(clean)})")
        s = summarise(clean)
        s.update({"file": f.name, "run_id": clean[0]["run_id"], "profile": main_profile,
                  "dropped_stale_snapshots": len(rows) - len(clean)})
        table.append(s)
        charts(clean, f"{main_profile}_{clean[0]['run_id']}")
    keys = ["file", "run_id", "profile", "snapshots", "dropped_stale_snapshots"] + \
           [k for k in table[0] if k not in ("file", "run_id", "profile", "snapshots", "dropped_stale_snapshots")]
    with (HERE / "summary_table.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader(); w.writerows(table)
    print("wrote summary_table.csv")


if __name__ == "__main__":
    main()
