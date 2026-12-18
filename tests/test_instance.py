"""Settings that let a second tracker run for another person: login check, alerts off,
CV rules, a tracker with no CV yet, and the CV source editor + import. Runs offline."""
import io
import json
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

FIXTURE = json.loads((HERE / "tests" / "fixtures" / "cv_content.json").read_text(encoding="utf-8"))
DESC = "We need someone for freight and procurement. " * 10
LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


class Base(unittest.TestCase):
    def setUp(self):
        with server.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("DELETE FROM cv_drafts")
        self.c = server.app.test_client()
        self.tmp = Path(tempfile.mkdtemp())
        self.cv = self.tmp / "cv_content.json"
        self.cv.write_text(json.dumps(FIXTURE), encoding="utf-8")
        p = mock.patch.object(server, "CV_SOURCE", self.cv)
        p.start()
        self.addCleanup(p.stop)

    def add_job(self):
        with server.connect() as con:
            cur = con.execute("INSERT INTO jobs(company, role, description) VALUES('Acme', 'Buyer', ?)", (DESC,))
            return cur.lastrowid


class AccessTests(Base):
    def test_allowed_email(self):
        with mock.patch.object(server, "ALLOWED_EMAIL", "friend@gmail.com"):
            self.assertEqual(self.c.get("/api/state").status_code, 403)
            r = self.c.get("/api/state", headers={"Cf-Access-Authenticated-User-Email": "someone@gmail.com"})
            self.assertEqual(r.status_code, 403)
            r = self.c.get("/api/state", headers={"Cf-Access-Authenticated-User-Email": "Friend@Gmail.com"})
            self.assertEqual(r.status_code, 200)

    def test_no_email_check_by_default(self):
        with mock.patch.object(server, "ALLOWED_EMAIL", ""):
            self.assertEqual(self.c.get("/api/state").status_code, 200)


class AlertTests(Base):
    def test_ntfy_off(self):
        with mock.patch.object(server, "NTFY_URL", ""), mock.patch("urllib.request.urlopen") as op:
            server.ntfy("t", "m")
        op.assert_not_called()

    def test_ntfy_on(self):
        with mock.patch.object(server, "NTFY_URL", "https://ntfy.example/x"), mock.patch("urllib.request.urlopen") as op:
            server.ntfy("t", "m")
        op.assert_called_once()


class CvRuleTests(Base):
    def draft_prompt(self):
        jid = self.add_job()
        reply = {"base": "nope", "subtitle": "Buyer", "profile": "Procurement person.", "skills": ["Incoterms"], "reason": "x"}
        with mock.patch.object(server, "ask_claude", return_value=reply) as ask, mock.patch.object(server, "render_cv"):
            r = self.c.post(f"/api/jobs/{jid}/cv")
        self.assertEqual(r.status_code, 200, r.json)
        draft = self.c.get(f"/api/jobs/{jid}").json["drafts"][0]
        return ask.call_args.args[3], draft

    def test_default_rules_are_the_owners(self):
        system, draft = self.draft_prompt()
        self.assertIn("Tailor Alex's CV", system)
        self.assertIn("Never mention team or people management.", system)
        self.assertIn("Alex doesn't write code by hand", system)
        self.assertEqual(draft["base"], "operations")      # unknown base falls back to the main version

    def test_no_rules(self):
        with mock.patch.object(server, "CV_RULES", ""):
            system, _ = self.draft_prompt()
        self.assertNotIn("people management", system)
        self.assertIn("doesn't show. Skills must be copied", system)

    def test_people_warning_switch(self):
        text = "Led a team of 5 buyers."
        self.assertTrue(server.cv_warnings(FIXTURE, "operations", "x", text))
        with mock.patch.object(server, "WARN_PEOPLE_MANAGEMENT", False):
            self.assertEqual(server.cv_warnings(FIXTURE, "operations", "x", "Led a team of buyers."), [])

    def test_main_version(self):
        self.assertEqual(server.main_version(FIXTURE), "operations")
        other = {**FIXTURE, "versions": {"main": FIXTURE["versions"]["operations"]}}
        self.assertEqual(server.main_version(other), "main")
        self.assertEqual(server.main_version({**FIXTURE, "default_version": "procurement"}), "procurement")


class NoCvTests(Base):
    def setUp(self):
        super().setUp()
        self.cv.unlink()

    def test_state_and_pages_work(self):
        st = self.c.get("/api/state").json
        self.assertFalse(st["cv_ready"])
        self.assertEqual(self.c.get("/api/skills").json["cv"], [])
        self.assertIsNone(self.c.get("/api/cv-source").json["content"])

    def test_add_job_waits_for_cv(self):
        r = self.c.post("/api/jobs", json={"company": "Acme", "role": "Buyer", "description": DESC})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Add your CV first", r.json["warning"])
        self.assertEqual(self.c.get(f"/api/jobs/{r.json['id']}").json["skills"], [])

    def test_draft_refused(self):
        jid = self.add_job()
        r = self.c.post(f"/api/jobs/{jid}/cv")
        self.assertEqual(r.status_code, 400)


class CvSourceTests(Base):
    def test_save_checks_and_keeps_backup(self):
        bad = {**FIXTURE, "contact": ["only one line"], "languages": "English"}
        r = self.c.put("/api/cv-source", json={"content": bad})
        self.assertEqual(r.status_code, 400)
        self.assertIn("contact", r.json["error"])
        self.assertIn("languages", r.json["error"])
        new = {**FIXTURE, "name": "Sam Other"}
        r = self.c.put("/api/cv-source", json={"content": new})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(json.loads(self.cv.read_text(encoding="utf-8"))["name"], "Sam Other")
        self.assertEqual(json.loads((self.tmp / "cv_content.json.bak").read_text(encoding="utf-8"))["name"], "Alex Example")

    def test_fixture_is_valid(self):
        self.assertEqual(server.cv_problems(FIXTURE), [])

    def test_import_from_text(self):
        reply = {"name": "Sam Other", "contact": ["Sofia", "sam@example.com"], "subtitle": "Buyer", "profile": "Buyer.",
                 "skills": ["Excel"], "experience": [{"title": "Buyer, X", "dates": "2020 - now", "bullets": ["Bought things."]}],
                 "education": [{"degree": "BA", "school": "Uni"}], "languages": ["English"]}
        with mock.patch.object(server, "ask_claude", return_value=reply) as ask:
            r = self.c.post("/api/cv-source/import", data={"text": "CV text " * 40})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["problems"], [])
        self.assertEqual(r.json["content"]["versions"]["main"]["skills"], ["Excel"])
        self.assertEqual(r.json["content"]["experience"][0]["bullets"], [{"text": "Bought things."}])
        self.assertIn("<cv>", ask.call_args.args[4])
        # nothing is saved by an import
        self.assertEqual(json.loads(self.cv.read_text(encoding="utf-8"))["name"], "Alex Example")

    def test_import_needs_text(self):
        r = self.c.post("/api/cv-source/import", data={"text": "short"})
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/cv-source/import", data={"file": (io.BytesIO(b"not a pdf"), "cv.pdf")})
        self.assertEqual(r.status_code, 400)

    def test_download_name_from_cv(self):
        jid = self.add_job()
        with server.connect() as con:
            did = con.execute("INSERT INTO cv_drafts(job_id, base, subtitle, profile, skills, created) "
                              "VALUES(?, 'operations', 's', 'p', '[]', 'x')", (jid,)).lastrowid
        server.CV_DIR.mkdir(exist_ok=True)
        (server.CV_DIR / f"{did}.pdf").write_bytes(b"%PDF-1.4")
        r = self.c.get(f"/api/cv/{did}/pdf?download=1")
        self.assertIn("Alex Example CV - Acme.pdf", r.headers["Content-Disposition"])


if __name__ == "__main__":
    unittest.main()
