import unittest

from outreach import ab


class ABTest(unittest.TestCase):
    def test_groups_by_version_and_play_and_counts_replies(self):
        msgs = [
            {"kind": "cold", "status": "sent", "play": "question"},
            {"kind": "cold", "status": "replied", "play": "question"},
            {"kind": "cold", "status": "replied", "play": "question", "email_version": "v2", "attached": "x.pdf"},
            {"kind": "cold", "status": "bounced", "play": "question", "email_version": "v2"},
            {"kind": "cold", "status": "draft", "play": "question", "email_version": "v2"},
            {"kind": "followup", "status": "sent", "play": "question", "email_version": "v2"},
        ]
        rows = {(r["version"], r["play"]): r for r in ab.report(msgs)}
        self.assertEqual(rows[("v1", "question")]["sent"], 2)
        self.assertEqual(rows[("v1", "question")]["reply_rate"], 50.0)
        self.assertEqual(rows[("v2", "question")]["sent"], 2)
        self.assertEqual(rows[("v2", "question")]["reply_rate"], 100.0)  # the bounce is not delivered
        by_attachment = {r["attachment"]: r["sent"] for r in ab.report(msgs, ("attachment",))}
        self.assertEqual(by_attachment, {"no resume": 3, "resume": 1})
        self.assertIn("reply %", ab.render(ab.report(msgs), ("version", "play")))


if __name__ == "__main__":
    unittest.main()
