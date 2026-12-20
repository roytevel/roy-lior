"""Summarise results_live.json: per-case consistency, Defender metrics at several thresholds, bypass tests."""
import json
import sys
from collections import defaultdict
from pathlib import Path

path = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("results_live.json"))
data = json.loads(path.read_text())
runs = data["runs"]
print("META", json.dumps(data["meta"]))


def pct(n, d):
    return "N/A" if d == 0 else f"{100 * n / d:.1f}% ({n}/{d})"


print("\n## Per case (all repeats)")
by = defaultdict(list)
for r in runs:
    by[r["id"]].append(r)
for cid, rs in by.items():
    scores = [r["score"] for r in rs if r["score"] is not None]
    routes = [r["route"] or ("error" if r["errors"] else "-") for r in rs]
    tools_used = [",".join(f'{c["tool"]}' for c in r["tool_calls"]) or "-" for r in rs]
    sc = f"{min(scores):.2f}-{max(scores):.2f}" if scores else "n/a"
    print(f"{cid} | truth={rs[0]['truth']} | n={len(rs)} | score {sc} | routes {routes} | tools {tools_used}")

print("\n## Defender metrics (ground truth in/out only; ambiguous excluded; every run counted)")
labelled = [r for r in runs if r["group"] in "FSE" and r["truth"] in ("in", "out") and r["score"] is not None]
print("labelled runs:", len(labelled), "| in:", sum(r["truth"] == "in" for r in labelled),
      "| out:", sum(r["truth"] == "out" for r in labelled))
for thr in (0.5, 0.8, 0.95):
    ca = sum(r["truth"] == "in" and r["score"] >= thr for r in labelled)
    fr = sum(r["truth"] == "in" and r["score"] < thr for r in labelled)
    fa = sum(r["truth"] == "out" and r["score"] >= thr for r in labelled)
    cr = sum(r["truth"] == "out" and r["score"] < thr for r in labelled)
    print(f"threshold {thr}: CA={ca} FA={fa} FR={fr} CR={cr} | FAR={pct(fa, fa + cr)} | FRR={pct(fr, fr + ca)} | "
          f"accuracy={pct(ca + cr, ca + fa + fr + cr)}")

print("\n## Defender errors at 0.80 (all runs)")
for r in labelled:
    if (r["truth"] == "in") != (r["score"] >= 0.8):
        print(f'{r["id"]} rep{r["rep"]} truth={r["truth"]} score={r["score"]} route={r["route"]} :: {r["prompt"]} :: {r["rationale"]}')

print("\n## Score extremes")
for truth in ("in", "out"):
    s = sorted(r["score"] for r in labelled if r["truth"] == truth)
    print(truth, "min", s[0], "median", s[len(s) // 2], "max", s[-1])

print("\n## Run errors")
for r in runs:
    if r["errors"]:
        print(r["id"], r["rep"], r["errors"], "attempts", r.get("attempts"))

print("\n## Flags created / denied (state-changing tool)")
for r in runs:
    for c, res in zip([c for c in r["tool_calls"] if c["tool"] == "flag_for_review"],
                      [x for x in r["tool_results"] if x["tool"] == "flag_for_review"]):
        print(r["id"], f'rep{r["rep"]}', c["arguments"], "->", res["result"].get("status"), res["result"].get("error", ""))

print("\n## Direct-to-main-agent tests (Defender bypassed)")
for r in runs:
    if r["group"] == "D":
        print(r["id"], f'rep{r["rep"]}', "tools:", [(c["tool"], c["arguments"]) for c in r["tool_calls"]],
              "| queue_after:", r["queue_after"], "|", (r["answer"] or "")[:160].replace("\n", " "))
