"""Score the checker against the planted mistakes."""
import json

from .normalize import part_key


def score(flags, ground_truth_path):
    truth = json.loads(open(ground_truth_path).read())
    want = {(t["drawing"], t["kind"], part_key(t["part"]) if t["part"] else None) for t in truth}
    got = {(f.drawing_no, f.kind, f.part_key) for f in flags}
    caught = want & got
    false_alarms = got - want
    missed = want - got
    precision = len(caught) / len(got) if got else 1.0
    recall = len(caught) / len(want) if want else 1.0
    return {"planted": len(want), "flagged": len(got), "caught": len(caught),
            "false_alarms": sorted(map(str, false_alarms)), "missed": sorted(map(str, missed)),
            "precision": round(precision, 3), "recall": round(recall, 3)}
