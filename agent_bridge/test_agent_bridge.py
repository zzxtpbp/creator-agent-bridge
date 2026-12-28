import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_bridge import (BASE, check_negotiation_items, filter_creators,
                          plan_invite_batch, run)


def batch(n):
    rows = [{"creatorId": str(i)} for i in range(n)]
    project = {"expired": False, "directory": {str(i): f"u{i}@example.org" for i in range(n)}}
    return rows, project


class BridgeTest(unittest.TestCase):
    def test_screen(self):
        c = {"creatorId": "b", "platform": "TikTok", "hasContact": True,
             "name": "Alice", "followers": 10, "avgViews": 25}
        data = [c, dict(c, creatorId="a"), dict(c, hasContact=1), dict(c, platform="X")]
        criteria = {"mode": "keyword", "aiQuery": "AL", "followerMin": 10, "avgViewsMax": 25}
        self.assertEqual([r["creatorId"] for r in filter_creators(data, criteria)], ["a", "b"])

    def test_no_override(self):
        with self.assertRaises(ValueError):
            plan_invite_batch([{"creatorId": "a", "email": "x@example.org"}], {})

    def test_dedup(self):
        rows, p = batch(201)
        p["directory"]["200"] = " U0@example.org "
        out = plan_invite_batch(rows + rows[:1], p)
        self.assertEqual(out[-2]["result"], "duplicate/duplicate_email")
        self.assertEqual(out[-1]["result"], "duplicate/duplicate_in_request")
        self.assertNotIn("@", str(out))

    def test_limits(self):
        with self.assertRaisesRegex(ValueError, "too_many_emails"):
            plan_invite_batch(*batch(201))
        with self.assertRaisesRegex(ValueError, "too_many_rows"):
            plan_invite_batch([{"creatorId": "a"}] * 1001, {})

    def test_invalid_address(self):
        rows, p = batch(2)
        p["directory"]["0"] = "user@"
        self.assertEqual(plan_invite_batch(rows, p)[0]["result"], "skipped/no_email")

    def test_project(self):
        rows, p = batch(2)
        p["expired"] = True
        self.assertEqual(plan_invite_batch(rows, p)[0]["result"], "skipped/project_expired")
        p.update(expired=False, history={"0": "queued"})
        self.assertEqual(plan_invite_batch(rows, p)[0]["result"], "duplicate/already_queued_or_sent")

    def test_alignment(self):
        self.assertTrue(check_negotiation_items([1], ["video"]))
        self.assertFalse(check_negotiation_items([], ["video"]))

    def test_repeatable(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            run(BASE / "fixtures", dest)
            report = dest / "report.md"
            original = report.read_bytes()
            run(BASE / "fixtures", dest)
            self.assertEqual(original, report.read_bytes())
            lines = original.decode().splitlines()
            self.assertTrue(any("drain_budget_exceeded" in l and "需重试" in l for l in lines))
            self.assertTrue(all("已发送" not in l for l in lines if "skipped" in l or "duplicate" in l))
            log = (dest / "errors.log").read_text(encoding="utf-8")
            for code in ("missing_field", "429", "401", "403"):
                self.assertIn(code, log)

    def test_bad_json(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.json").write_text("{", encoding="utf-8")
            (root / "b.json").write_text('[{"id":"ok","status":"queued"}]', encoding="utf-8")
            run(root, root)
            self.assertIn("invalid_json", (root / "errors.log").read_text(encoding="utf-8"))
            self.assertIn("ok", (root / "report.md").read_text(encoding="utf-8"))


    def test_mock_error_isolation(self):
        def limited(name, params):
            raise PermissionError(401, "raw_upstream_private_text")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "data.json").write_text('[{"id":"a","tool":"screen_creators","params":{}},{"id":"b","status":"queued"}]',encoding="utf8")
            run(folder, folder, tool=limited)
            log = (folder / "errors.log").read_text(encoding="utf8")
            self.assertIn("a 401", log)
            self.assertNotIn("raw_upstream", log)
            self.assertIn("queued", (folder/"report.md").read_text(encoding="utf8"))

    def test_batch_bad_row(self):
        rows, p = batch(2)
        out = plan_invite_batch([rows[0], {}, rows[1]], p)
        self.assertEqual([r["result"] for r in out], ["planned", "failed/missing_field", "planned"])

    def test_retry_reason(self):
        from agent_bridge import classify
        self.assertIn("需重试", classify("drain_budget_exceeded")[1])

    def test_thread(self):
        self.assertFalse(check_negotiation_items([], []))
        self.assertFalse(check_negotiation_items([{"deliverableId":"B"}], [{"deliverableId":"A"}]))

    def test_custom_fields(self):
        from agent_bridge import call_tool
        with self.assertRaises((ValueError, PermissionError)):
            call_tool("plan_invite_batch", {"creators": [], "project": {}, "email":"override@example.org"})

    def test_injected_http(self):
        from urllib.error import HTTPError
        def limited(name, params):
            raise HTTPError("https://example.org", 429, "sensitive_response", {}, None)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "bad.json").write_text('[{"id":"limit","tool":"screen_creators","params":{}},{"id":"last","status":"sent"}]',encoding="utf8")
            run(folder, folder, limited)
            self.assertEqual((folder / "errors.log").read_text(encoding="utf8"), "limit 429"+chr(10))
            self.assertIn("last", (folder/"report.md").read_text(encoding="utf8"))

    def test_draft_permissions(self):
        from agent_bridge import call_tool
        args = {"threadId":"thread1","negotiationItems":[{"deliverableId":k,"proposal":"draft"} for k in ("video","post")]}
        self.assertTrue(call_tool("draft_negotiation",args))
        for key in ("idempotencyKey", "threadVersion"):
            with self.assertRaises(PermissionError):
                call_tool("draft_negotiation",dict(args, **{key:1}))

if __name__ == "__main__":
    unittest.main()
