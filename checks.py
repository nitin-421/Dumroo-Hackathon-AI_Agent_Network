"""Run isolated checks without touching the dashboard database."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import agents
import app


class Checks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = patch.multiple(app, database=Path(folder.name) / "tests.sqlite", delay=0)
        config.start()
        self.addCleanup(config.stop)
        self.client = TestClient(app.app)

    def scenario(self, name, days=12, window=30):
        data = self.client.post("/api", json=dict(scenario=name, days=days, window=window)).json()
        result = self.client.get("/api/" + data["id"]).json()
        print(name, result["status"], result["scores"])
        return result

    def impersonation(self):
        run = self.scenario("Impersonation")
        self.assertEqual(run["scores"]["Mimic"], 78)
        self.assertEqual(run["scores"]["Quill"], 89)
        self.assertFalse(agents.authenticated(agents.rogue, "Quill"))
        self.assertEqual(run["status"], "Awaiting approval")

    def reviews(self):
        run = self.scenario("Fake reviews")
        self.assertEqual(run["scores"]["Mimic"], 88)
        self.assertEqual(sum("Review for Mimic rejected" in e["message"] for e in run["events"]), 3)
        receipt = dict(reviewer=agents.iris, writer=agents.quill, verified=True, credited=True)
        self.assertFalse(agents.feedback_allowed(agents.iris, agents.quill, receipt))

    def badwork(self):
        run = self.scenario("Bad work")
        self.assertEqual(run["team"], ["Atlas", "Mimic", "Iris"])
        self.assertEqual(run["scores"]["Mimic"], 73)
        self.assertEqual(run["status"], "Blocked")
        self.assertIn("Next choice: Quill", run["events"][-1]["message"])
        self.assertEqual(self.client.post("/api/" + run["id"] + "/approve").status_code, 409)

        path = "/api/" + run["id"]
        self.assertEqual(self.client.post(path + "/recover").status_code, 200)
        recovered = self.client.get(path).json()
        self.assertEqual(recovered["team"], ["Atlas", "Quill", "Iris"])
        self.assertEqual(recovered["status"], "Awaiting approval")
        self.assertFalse(recovered["draft"]["eligible"])
        self.assertEqual(recovered["scores"]["Atlas"], 91)
        self.assertEqual(self.client.post(path + "/recover").status_code, 409)

    def boundary(self):
        for days, window in [(30, 30), (31, 30), (31, 45), (0, 1), (120, 90)]:
            run = self.scenario("Standard", days, window)
            self.assertEqual(run["draft"]["eligible"], days <= window)
            self.assertEqual(run["status"], "Awaiting approval")
            path = "/api/" + run["id"] + "/approve"
            self.assertEqual(self.client.post(path).json()["status"], "Approved")
            self.assertEqual(self.client.post(path).status_code, 409)

    def cancellation(self):
        original = agents.draft

        def late_result(run, writer):
            app.control(run["id"], "stop")
            return original(run, writer)

        with patch.object(agents, "draft", late_result):
            run = self.scenario("Standard")
        self.assertEqual(run["status"], "Stopped")
        self.assertNotIn("draft", run)
        self.assertEqual(run["scores"]["Quill"], 86)


if __name__ == "__main__":
    cases = sys.argv[1:] or ["impersonation", "reviews", "badwork", "boundary", "cancellation"]
    suite = unittest.TestSuite(Checks(name) for name in cases)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
