"""v2.5: the Agent Manager.

Several agents at once, each in its own private copy of the project; one list of what needs the
user; files that more than one agent changed; and PULSE.md, the project knowledge every agent reads."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse.argon import agent as A  # noqa: E402


def call(tool, **args):
    return {"name": tool, "args": args}


class Manager(unittest.TestCase):
    def setUp(self):
        from pulse.argon.server import Argon
        self.env_backup = dict(os.environ)
        self.dir = tempfile.mkdtemp(prefix="pulse-v25-")
        os.environ["PULSE_REGISTRY"] = os.path.join(self.dir, "reg")    # never the real registry
        self.proj = os.path.join(self.dir, "clinic")
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "pulse.json"), "w") as fh:
            fh.write('{"name": "clinic", "version": "0.1.0", "dependencies": {}}')
        with open(os.path.join(self.proj, "ward.pulse"), "w") as fh:
            fh.write("kg w = 16 kg;\necho w;\n")
        self.app = Argon(self.proj)
        self.n = 0

    def tearDown(self):
        for s in list(self.app._agents().values()):
            s.close()
        shutil.rmtree(self.app.bin, ignore_errors=True)
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, turns, task="go", mode="review"):
        self.n += 1
        path = os.path.join(self.dir, f"script{self.n}.json")
        with open(path, "w") as fh:
            json.dump(turns, fh)
        os.environ["PULSE_AGENT_SCRIPT"] = path
        return self.app.agent_start("script", "", mode, task)["id"]

    def settle(self, aid, want=("idle", "done", "waiting", "error"), timeout=60, pending=0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            row = next(r for r in self.app.agent_list()["agents"] if r["id"] == aid)
            if row["state"] in want and row["pending"] >= pending:
                return row
            time.sleep(0.05)
        self.fail(f"agent {aid} never reached {want}")

    def test_titles_states_and_needs_you(self):
        a = self.start([{"calls": [call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w * 2;")]},
                        {"calls": [call("finish", summary="doubled")]}], task="Double the ward echo\nmore detail")
        b = self.start([{"calls": [call("library_remove", name="bmi")]}], task="Remove bmi")
        ra = self.settle(a, ("done",))
        rb = self.settle(b, ("waiting",))
        self.assertEqual(ra["title"], "Double the ward echo")
        self.assertEqual((ra["pending"], ra["files"]), (1, ["ward.pulse"]))
        self.assertEqual(rb["waiting"][0]["title"].lower().count("bmi"), 1)
        lst = self.app.agent_list()
        self.assertEqual([r["id"] for r in lst["agents"]], [b, a])        # newest first
        self.assertEqual(lst["needs_you"], 2)                            # one review + one approval
        self.app.agent_decide(b, rb["waiting"][0]["id"], False)
        self.settle(b, ("idle", "done", "error"))
        self.app.agent_review(a, "accept", "ward.pulse")
        self.assertEqual(self.app.agent_list()["needs_you"], 0)

    def test_cap_and_close(self):
        ids = [self.start([{"text": "hi"}]) for _ in range(A.MAX_SESSIONS)]
        with self.assertRaises(Exception) as cm:
            self.start([{"text": "hi"}])
        self.assertIn("Agent Manager", str(cm.exception))
        self.app.agent_close(ids[0])
        self.start([{"text": "hi"}])                                     # room again
        self.assertEqual(len(self.app.agent_list()["agents"]), A.MAX_SESSIONS)

    def test_parallel_copies_overlap_and_conflict(self):
        one = [{"calls": [call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w * 2;")]}]
        two = [{"calls": [call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w + 1 kg;")]}]
        a, b = self.start(one), self.start(two)
        self.settle(a, pending=1), self.settle(b, pending=1)
        self.assertNotEqual(self.app.agent(a).shadow, self.app.agent(b).shadow)   # separate private copies
        self.assertEqual(sorted(self.app.agent_list()["overlaps"]["ward.pulse"]), sorted([a, b]))
        self.assertTrue(self.app.agent_review(a, "accept", "ward.pulse")["results"][0].get("ok"))
        r = self.app.agent_review(b, "accept", "ward.pulse")["results"][0]
        self.assertIn("changed in the editor", r["error"])               # b cannot overwrite a silently
        self.assertIn("w * 2", open(os.path.join(self.proj, "ward.pulse")).read())
        self.assertEqual(self.app.agent_list()["overlaps"], {})

    def test_knowledge_file(self):
        self.assertIsNone(self.app.agent_list()["knowledge"])
        r = self.app.agent_knowledge()
        self.assertEqual(r, {"path": "PULSE.md", "created": True})
        self.assertEqual(self.app.agent_knowledge()["created"], False)  # never overwritten
        self.assertEqual(self.app.agent_list()["knowledge"], "PULSE.md")
        with open(os.path.join(self.proj, "PULSE.md"), "w") as fh:
            fh.write("Always dose paediatric paracetamol at 15 mg/kg.\n")
        seen = {}
        real = A.system_prompt

        def spy(name, knowledge):
            seen["k"] = knowledge
            return real(name, knowledge)
        with mock.patch.object(A, "system_prompt", spy):
            self.start([{"text": "ok"}])
        self.assertIn("15 mg/kg", seen["k"])
        self.assertIn("15 mg/kg", real("clinic", seen["k"]))

    def test_list_route(self):
        from pulse.argon import server
        self.assertIn("agent/list", open(server.__file__).read())
        self.assertIn("agent/knowledge", open(server.__file__).read())


if __name__ == "__main__":
    unittest.main()
