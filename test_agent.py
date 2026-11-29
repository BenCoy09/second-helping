"""Offline tests: run the real agent code against the mock connector gateways.
    python3 -m unittest -v
No network, no credits, no keys.
"""
import json
import os
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path

import agent
import mock_gateway


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mock_gateway.VECTORS.clear()
        mock_gateway.INDEXES.clear()
        cls.srv = HTTPServer(("127.0.0.1", 0), mock_gateway.H)
        port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        for name in agent.CONNECTORS:
            os.environ[f"{name}_URL"] = f"http://127.0.0.1:{port}/{name.lower()}"
        cls.tmp = tempfile.TemporaryDirectory()
        agent.STATE_FILE = Path(cls.tmp.name) / "state.json"
        agent.SITE = Path(cls.tmp.name) / "site"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        if agent.STATE_FILE.exists():
            agent.STATE_FILE.unlink()

    def test_gemini_native_call(self):
        port = self.srv.server_address[1]
        os.environ["GEMINI_URL"] = f"http://127.0.0.1:{port}/gemini"
        os.environ["GEMINI_MODEL"] = "gemini-mock"
        try:
            out = agent.parse_json(agent.ollama([
                {"role": "system", "content": "You are a skeptic."},
                {"role": "user", "content": "rate this"}]))
            self.assertIn("fit", out)
            self.assertEqual(agent.COUNTS["gemini"] >= 1, True)
        finally:
            os.environ.pop("GEMINI_URL"); os.environ.pop("GEMINI_MODEL")

    # ---- pure logic
    def test_expired_deadline_forces_skip(self):
        self.assertTrue(agent.expired("2020-01-05"))
        self.assertFalse(agent.expired("2099-12-31"))
        self.assertFalse(agent.expired(None))
        self.assertEqual(agent.decide({"fit": 95, "confidence": 1.0, "deadline": "2020-01-05"}), "skip")

    def test_parse_json_handles_code_fences(self):
        self.assertEqual(agent.parse_json('```json\n{"fit": 5}\n```'), {"fit": 5})

    def test_decide_abstains_when_confidence_low(self):
        self.assertEqual(agent.decide({"fit": 95, "confidence": 0.4}), "abstain")
        self.assertEqual(agent.decide({"fit": 95, "confidence": 0.9}), "act")
        self.assertEqual(agent.decide({"fit": 30, "confidence": 0.9}), "skip")

    def test_confidence_is_agreement_between_two_judges(self):
        answers = iter(['{"fit": 90, "act_now": true, "why": "a"}',
                        '{"fit": 30, "act_now": false, "why": "b"}'])
        orig = agent.ollama
        agent.ollama = lambda *a, **k: next(answers)
        try:
            j = agent.judge({"about": "x", "keywords": "y"},
                            {"title": "t", "url": "https://e.com", "text": "z"}, [])
        finally:
            agent.ollama = orig
        self.assertEqual(j["fit"], 60)
        self.assertLessEqual(j["confidence"], 0.15)  # 1 - 0.6 - 0.25 penalty

    def test_non_http_urls_are_rejected(self):
        self.assertFalse(agent.is_http("javascript:alert(1)"))
        self.assertFalse(agent.is_http("data:text/html,hi"))
        self.assertTrue(agent.is_http("https://example.com/x"))

    def test_audit_finds_key_looking_strings(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "ok.txt").write_text("nothing to see")
            self.assertEqual(agent.audit_no_keys(d), [])
            (Path(d) / "leak.txt").write_text("key=" + "sk-" + "a" * 30)
            self.assertEqual(agent.audit_no_keys(d), ["leak.txt"])

    # ---- end to end against the mock gateways
    def run_agent(self, *args):
        profile = {"name": "t", "about": "dev", "keywords": "ai", "must_have": [], "avoid": [],
                   "lanes": {"hackathons": ["hackathon open now"]}}
        orig = agent.load_profile
        agent.load_profile = lambda: profile
        try:
            agent.cmd_run(list(args))
        finally:
            agent.load_profile = orig

    def test_full_run_writes_brief_and_dedupes(self):
        self.run_agent("--limit", "4")
        page = (agent.SITE / "index.html").read_text()
        self.assertIn("Take a second helping", page)
        self.assertIn("Key audit", page)
        brief = json.loads((agent.SITE / "brief.json").read_text())
        first_ids = {i["id"] for i in brief["items"]}
        self.assertGreater(len(first_ids), 0)
        decisions = {i["decision"] for i in brief["items"]}
        self.assertTrue(decisions <= {"act", "later", "abstain", "skip"})
        self.run_agent("--limit", "4")  # --limit leaves some unseen; nothing seen may repeat
        again = json.loads((agent.SITE / "brief.json").read_text())
        self.assertFalse(first_ids & {i["id"] for i in again["items"]})

    def test_attention_budget_caps_interruptions(self):
        os.environ["ATTENTION_MAX"] = "1"
        os.environ["CONF_MIN"] = "0"  # never abstain, so many items qualify
        os.environ["ACT_MIN"] = "0"
        try:
            self.run_agent("--limit", "4")
        finally:
            for k in ("ATTENTION_MAX", "CONF_MIN", "ACT_MIN"):
                os.environ.pop(k)
        brief = json.loads((agent.SITE / "brief.json").read_text())
        self.assertEqual(sum(i["decision"] == "act" for i in brief["items"]), 1)

    def test_feedback_is_remembered(self):
        self.run_agent("--limit", "2")
        state = agent.load_state()
        uid = next(iter(state["seen"]))
        agent.cmd_feedback([uid, "like"])
        self.assertEqual(agent.load_state()["feedback"][0]["verdict"], "like")
        self.assertIn(uid, mock_gateway.VECTORS)

    def test_brief_escapes_html(self):
        r = {"title": "<script>x</script>", "url": "https://e.com/?a=1&b=2", "lane": "l", "fit": 1,
             "confidence": 1, "id": "abc12345", "why": "<b>w</b>", "doubt": "d", "deadline": None}
        out = agent.card(r, "act")
        self.assertNotIn("<script>x", out)
        self.assertIn("&lt;script&gt;", out)

class LiveRoomTests(unittest.TestCase):
    def test_clean_strips_markup_and_limits(self):
        import live
        out = live._clean("<b>hi</b>\x00there", 100)
        self.assertNotIn("<", out)
        self.assertNotIn(">", out)
        self.assertEqual(len(live._clean("x" * 500, 120)), 120)

    def test_examples_match_page_chips(self):
        import live
        page = (Path(__file__).parent / "web" / "index.html").read_text()
        for e in live.EXAMPLES:
            self.assertIn(e["keywords"], page)
            self.assertIn(e["about"], page)

    def test_identical_scan_is_served_from_cache(self):
        import io, json as j, live
        e = live.EXAMPLES[0]
        live.CACHE[live._key(e["lane"], e["about"], e["keywords"])] = {
            "items": [{"title": "t", "url": "https://x.y", "fit": 80}], "at": __import__("time").time()}
        sent = {}

        class H:
            headers = {"Content-Length": "0"}
            client_address = ("1.2.3.4", 1)
            wfile = io.BytesIO()
            def send_response(self, c): sent["code"] = c
            def send_header(self, *a): pass
            def end_headers(self): pass
        body = j.dumps({"lane": e["lane"], "about": e["about"], "keywords": e["keywords"]}).encode()
        h = H(); h.headers = {"Content-Length": str(len(body))}; h.rfile = io.BytesIO(body)
        live.handle_post(h, agent)
        self.assertEqual(sent["code"], 202)
        job = [v for v in live.JOBS.values() if v.get("cached_at")]
        self.assertTrue(job and job[-1]["status"] == "done")

    def test_social_posts_are_blocked(self):
        self.assertTrue(agent.blocked("https://www.facebook.com/x/posts/1"))
        self.assertTrue(agent.blocked("https://x.com/a/status/1"))
        self.assertFalse(agent.blocked("https://devpost.com/hackathons"))

    def test_clean_markdown_keeps_words_drops_markup(self):
        out = agent.clean_markdown("# Hi ![logo](https://x.y/a.webp) see [the rules](https://x.y/r) now https://z.z")
        self.assertIn("the rules", out)
        self.assertNotIn("http", out)
        self.assertNotIn("![", out)

    def test_language_filter_drops_french_keeps_english(self):
        fr = "Qu'est-ce qu'un hackathon ? La veille IA des decideurs francophones. Voir tous les resultats de la recherche dans les contenus de notre site."
        en = "A hackathon is a event where you build a project with your team and the best projects win prizes for the community."
        self.assertFalse(agent.looks_english(fr))
        self.assertTrue(agent.looks_english(en))
        self.assertTrue(agent.looks_english("Open call. Prize pool."))

    def test_lanes_defined(self):
        import live
        self.assertEqual(set(live.LANES), {"hackathons", "scholarships", "jobs"})


if __name__ == "__main__":
    unittest.main()
