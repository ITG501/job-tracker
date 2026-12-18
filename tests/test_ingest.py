"""n8n alert ingest: LinkedIn and jobs.bg jobs, duplicates, and jobs.bg digests kept out of the mail sorter.
Runs offline: scoring is not started and Claude is never called."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if "server" not in sys.modules:
    TMP = tempfile.mkdtemp()
    shutil.copy(HERE / "tests" / "fixtures" / "cv_content.json", TMP)
    os.environ["JOB_TRACKER_DATA"] = TMP
    os.environ.setdefault("ANTHROPIC_API_KEY", "test")
    sys.path.insert(0, str(HERE))
import server  # noqa: E402

H = {"X-Ingest-Token": "test-token"}


class IngestTests(unittest.TestCase):
    def setUp(self):
        with server.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("DELETE FROM mail_updates")
        self.c = server.app.test_client()
        for p in (mock.patch.object(server, "INGEST_TOKEN", "test-token"),
                  mock.patch.object(server, "score_pending")):
            p.start()
            self.addCleanup(p.stop)

    def rows(self):
        with server.connect() as con:
            return [dict(r) for r in con.execute("SELECT company, role, location, url, source, external_id FROM jobs ORDER BY id")]

    def test_linkedin_unchanged(self):
        r = self.c.post("/api/ingest/alerts", headers=H, json={"jobs": [
            {"id": "4496029517", "title": "Supply Planner", "company": "CCEP", "location": "Sofia"}]})
        self.assertEqual(r.json, {"added": 1})
        self.assertEqual(self.rows()[0]["url"], "https://www.linkedin.com/jobs/view/4496029517/")
        self.assertEqual(self.rows()[0]["source"], "LinkedIn alert")
        self.assertEqual(self.rows()[0]["external_id"], "linkedin:4496029517")

    def test_jobsbg(self):
        job = {"id": "8706371", "title": "Спедитор", "company": "АДАНТИО ЕООД", "location": "София",
               "url": "https://www.jobs.bg/job/8706371", "source": "jobs.bg"}
        self.assertEqual(self.c.post("/api/ingest/alerts", headers=H, json={"jobs": [job]}).json, {"added": 1})
        row = self.rows()[0]
        self.assertEqual((row["url"], row["source"], row["external_id"]),
                         ("https://www.jobs.bg/job/8706371", "jobs.bg alert", "jobs.bg:8706371"))
        # the same job again (another saved search) is not added twice
        self.assertEqual(self.c.post("/api/ingest/alerts", headers=H, json={"jobs": [job]}).json, {"added": 0})

    def test_unknown_source_or_bad_id_ignored(self):
        r = self.c.post("/api/ingest/alerts", headers=H, json={"jobs": [
            {"id": "1", "title": "X", "company": "Y", "source": "elsewhere"},
            {"id": "../evil", "title": "X", "company": "Z", "source": "jobs.bg"}]})
        self.assertEqual(r.json, {"added": 0})

    def test_needs_token(self):
        self.assertEqual(self.c.post("/api/ingest/alerts", json={"jobs": []}).status_code, 403)

    def test_jobsbg_digest_not_sent_to_claude(self):
        with mock.patch.object(server, "ask_claude") as ask:
            r = self.c.post("/api/ingest/mail", headers=H, json={
                "from": '"jobs@jobs.bg" <jobs@jobs.bg>', "subject": "Обяви по имейл в Jobs.bg - София",
                "text": "това са най-новите обяви за работа", "message_id": "<x@jobs.bg>"})
        self.assertEqual(r.json, {"skipped": "no job words"})
        ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
