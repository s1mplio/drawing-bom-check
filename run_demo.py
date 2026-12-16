"""Run the whole demo: make samples, read them, check, score, write the review page.

    python run_demo.py
    python run_demo.py --ask "which drawings use part KEY-0806 at revision A?"
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from drawcheck.ask import answer
from drawcheck.checks import run_checks
from drawcheck.evaluate import score
from drawcheck.pipeline import DATA, build_graph
from drawcheck.review import write_review

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ask", help="ask a read-only question about the parts graph")
    args = parser.parse_args()

    if not (DATA / "drawings").exists():
        subprocess.run([sys.executable, str(DATA / "generate_samples.py")], check=True)

    graph, drawings = build_graph()
    if args.ask:
        print(answer(graph, args.ask))
        return

    flags = run_checks(graph)
    scores = score(flags, DATA / "ground_truth.json")

    OUT.mkdir(exist_ok=True)
    write_review(flags, graph, DATA / "drawings", OUT / "review.html", scores)
    (OUT / "graph.cypher").write_text(graph.to_cypher())
    (OUT / "flags.json").write_text(json.dumps([f.__dict__ for f in flags], indent=2))
    (OUT / "scores.json").write_text(json.dumps(scores, indent=2))

    print(f"Read {len(drawings)} drawings, {sum(len(d.parts) for d in drawings)} part lines")
    for f in flags:
        print(f"  [{f.kind}] {f.drawing_no}: {f.message}")
    print(f"Caught {scores['caught']} of {scores['planted']} planted mistakes, "
          f"{len(scores['false_alarms'])} false alarms "
          f"(precision {scores['precision']:.0%}, recall {scores['recall']:.0%})")
    print(f"Review page: {OUT / 'review.html'}")


if __name__ == "__main__":
    main()
