#!/usr/bin/env python3
"""Print eval score summary across all tasks."""
import ast
import json
import os
import sys

def main():
    base = os.path.join(os.path.dirname(__file__), "runs")
    results = []

    for t in sorted(os.listdir(base)):
        d = os.path.join(base, t)
        graded = os.path.join(d, "rubric.graded.json")
        log_f = os.path.join(d, "run.log")
        cal_f = os.path.join(d, "calibrate_analysis.json")

        if not os.path.isfile(graded):
            continue

        r = json.load(open(graded))
        n_items = len(r.get("rubrics", []))

        log_scores = {}
        if os.path.isfile(log_f):
            with open(log_f) as f:
                for line in f:
                    if "grade_trajectories" in line and "per_combo" in line:
                        try:
                            stats_str = line.split("step [grade_trajectories]: ")[1].strip()
                            stats = ast.literal_eval(stats_str)
                            for combo, info in stats.get("per_combo", {}).items():
                                summary = info.get("summary", {})
                                pr = summary.get("pass_rate", 0)
                                log_scores[combo] = round(pr * 5, 2)
                        except Exception:
                            pass

        cal_scores = {}
        if os.path.isfile(cal_f):
            try:
                cal_data = json.load(open(cal_f))
                for combo, info in cal_data.get("submissions", {}).items():
                    cal_scores[combo] = round(info.get("weighted_score", 0) * 5, 2)
            except Exception:
                pass

        results.append({
            "task": t,
            "items": n_items,
            "log_scores": log_scores,
            "cal_scores": cal_scores,
        })

    hdr = f"{'Task':<60} {'Items':>5}  {'Combo':>35}  {'Score/5':>7}"
    print(hdr)
    print("-" * len(hdr))

    all_scores = []
    for r in results:
        scores = r["cal_scores"] or r["log_scores"]
        if not scores:
            print(f"{r['task']:<60} {r['items']:>5}  {'(no scores)':>35}  {'N/A':>7}")
            continue
        first = True
        for combo, score in sorted(scores.items()):
            if "gpt-5.5" in combo:
                continue
            if first:
                print(f"{r['task']:<60} {r['items']:>5}  {combo:>35}  {score:>7}")
                first = False
            else:
                print(f"{'':60} {'':>5}  {combo:>35}  {score:>7}")
            all_scores.append(score)

    print("-" * len(hdr))
    if all_scores:
        avg = sum(all_scores) / len(all_scores)
        print(f"{'AVERAGE':60} {'':>5}  {'':>35}  {avg:>7.2f}")
        print(f"{'TOTAL COMBOS':60} {'':>5}  {'':>35}  {len(all_scores):>7}")

if __name__ == "__main__":
    main()
