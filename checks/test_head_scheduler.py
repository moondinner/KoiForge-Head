"""Offline validation of head scheduling. Uses no model files or online services."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.head.tasks import flows, scheduler
from apps.head.tasks.catalog import builtins


def wire(source, dest, pin, slot="0"):
    return {"id": "_".join([source, slot, dest, pin]), "from": dict(node=source, key=slot),
            "to": dict(node=dest, key=pin)}


def task(kinds, links):
    nodes = [dict(id=k, type=v, title=v, x=0, y=0, data={}) for k, v in kinds.items()]
    return dict(format=flows.FORMAT, id="test", name="test", nodes=nodes, links=links, frames=[])


class Host:
    def __init__(self):
        self.calls = []
        self.results = {}

    def invoke(self, node, inputs):
        self.calls.append(node["id"])
        args = {k: self.results[src][slot] for k, (src, slot) in inputs.items()}
        if node["type"] == "branch":
            out = dict(bool=args["condition"])
        else:
            out = {"0": False}
        self.results[node["id"]] = out
        return [], False


class Scheduling(unittest.TestCase):
    def setUp(self):
        self.catalog = builtins([])
        self.host = Host()
        self.events = []
        self.bp = task(dict(a="bool", b="PreviewAny", c="PreviewAny"),
                       [wire("a", "b", "source"), wire("a", "c", "source")])

    def run_task(self, bp, target=None):
        roots, _ = flows.validate(bp, self.catalog, run=True, target=target)
        scheduler.execute(self.host, {n["id"]: n for n in bp["nodes"]}, bp["links"],
                          roots, target, lambda **evt: self.events.append(evt))

    def test_shared_input_and_progress(self):
        self.run_task(self.bp)
        self.assertEqual(self.host.calls, ["a", "b", "c"])
        self.assertEqual(self.events[-1], dict(event="done", activated=self.host.calls))
        self.assertEqual(self.events[0]["link"], self.bp["links"][0]["id"])
        self.assertEqual([e["event"] for e in self.events[:-1]], ["start", "finish"] * 3)

    def test_target_does_not_trigger_sibling(self):
        self.run_task(self.bp, "c")
        self.assertEqual(self.host.calls, ["a", "c"])

    def test_false_branch_does_not_run_other_output(self):
        bp = task(dict(s="start", a="bool", b="branch", yes="bool", no="bool"),
                  [wire("s", "b", "exec", "exec"), wire("a", "b", "condition"),
                   wire("b", "yes", "exec", "true"), wire("b", "no", "exec", "false")])
        self.run_task(bp)
        self.assertEqual(self.host.calls, ["a", "b", "no"])

    def test_cycle_rejected_before_invocation(self):
        bp = task(dict(s="start", a="bool", b="bool"),
                  [wire("s", "a", "exec", "exec"), wire("a", "b", "exec", "exec"),
                   wire("b", "a", "exec", "exec")])
        with self.assertRaisesRegex(ValueError, "循环"):
            self.run_task(bp)
        self.assertFalse(self.host.calls)

    def test_legacy_import(self):
        self.bp["format"] = flows.LEGACY
        upgraded = flows.convert(json.dumps(self.bp).encode(), "old.json", self.catalog)
        self.assertEqual(upgraded, dict(self.bp, format=flows.FORMAT))
        self.run_task(upgraded)
        self.assertEqual(self.host.calls, ["a", "b", "c"])

    def test_failure_stops_dependents(self):
        def fail(*_):
            raise ValueError("upstream")
        self.host.invoke = fail
        with self.assertRaisesRegex(ValueError, "upstream"):
            self.run_task(self.bp)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0]["id"], "a")


if __name__ == "__main__":
    unittest.main()
