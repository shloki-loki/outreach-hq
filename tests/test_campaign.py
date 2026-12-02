import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from outreach import campaign, send, store
from outreach.util import load_config, now


def person(cid, name, email, role="founder", title="Co-Founder", status="verified"):
    return dict(id=cid, name=name, title=title, role_type=role, email=email, email_status=status)


def lead(i, contacts, **kw):
    base = dict(id=f"L{i:04d}", company=f"Co{i} Technologies Pvt Ltd", source="founder_reoutreach", type="company",
                stage="new", open=True, score={"total": 90 - i}, contacts=contacts)
    base.update(kw)
    return base


class CampaignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for target in (patch.object(store, "DATA_DIR", Path(temp.name) / "data"), patch.object(store, "sync", lambda *a, **k: None)):
            target.start()
            self.addCleanup(target.stop)
        # founder-v3 is off in config until Shlok approves its text (2026-12-02); these tests run it switched on
        real_load = campaign.load
        loader = patch.object(campaign, "load",
                              lambda i: dict(real_load(i), active=True) if i == "founder-v3" else real_load(i))
        loader.start()
        self.addCleanup(loader.stop)
        store.save("leads", {"leads": [
            lead(1, [person("C1", "Asha Rao", "asha@co1.com", title="Co-Founder & CTO"),
                     person("C2", "Dr. Vikram Shah", "vikram@co1.com", title="Co-Founder & CEO"),
                     person("C3", "Hr Team", "hr@co1.com", role="recruiter", title="Talent")]),
            lead(2, [person("C1", "Neha Jain", "neha@co2.com")], company="Co2 (YC W21)"),
            lead(3, [person("C1", "Gone Person", "gone@co3.com")]),                          # do-not-email
            lead(4, [person("C1", "Recent Person", "recent@co4.com")]),                      # emailed last week
            lead(5, [person("C1", "Guess Person", "guess@co5.com", status="guess")]),        # untrusted address
            lead(6, [person("C1", "Job Person", "job@co6.com")], source="linkedin", type="job"),
            lead(7, [person("C1", "Replied Person", "r@co7.com")], replied_at="2026-11-10T10:00:00+05:30"),
        ]})
        store.save("suppression", {"emails": {"gone@co3.com": {"reason": "already emailed"}}})
        store.save("messages", {"messages": [{"id": "M0001", "lead_id": "L0999", "contact_id": "C1", "to": "recent@co4.com",
                                              "kind": "cold", "status": "sent",
                                              "sent_at": (now() - timedelta(days=7)).isoformat()}]})

    def test_fills_name_and_company_and_passes_its_checks(self):
        self.assertEqual(campaign.company_name("Co2 (YC W21)"), "Co2")
        self.assertEqual(campaign.company_name("Acme Technologies Pvt Ltd"), "Acme Technologies")
        self.assertEqual(campaign.first_name("Dr. Vikram Shah"), "Vikram")
        template = campaign.load("founder-v3")
        subject, body = campaign.render(template, {"name": "Neha Jain"}, {"company": "Co2 (YC W21)"})
        self.assertEqual(subject, "strategy and ops at Co2")
        self.assertTrue(body.startswith("Hi Neha,"))
        self.assertEqual(campaign.check(subject, body, "Neha", "Co2"), [])
        self.assertTrue(campaign.check(subject, body.replace("Co2", "{company}"), "Neha", "Co2"))

    def test_founder_email_rotates_three_wordings(self):
        # Shlok, 2026-12-02: three wordings, so hundreds of identical emails do not leave one Gmail account.
        template = campaign.load("founder-v3")
        self.assertEqual([v["id"] for v in template["variants"]], ["a", "b", "c"])
        for variant in template["variants"]:
            subject, body = campaign.render(template, {"name": "Neha Jain"}, {"company": "Co2 (YC W21)"}, variant=variant)
            self.assertEqual(campaign.check(subject, body, "Neha", "Co2"), [], variant["id"])
            self.assertIn("resume", body)
        self.assertEqual(len({campaign.render(template, {"name": "N"}, {"company": "Co2"}, variant=v)[1]
                              for v in template["variants"]}), 3)
        picks = [campaign.pick_variant(template, f"p{i}@co{i}.com")["id"] for i in range(300)]
        self.assertTrue(all(picks.count(v) > 60 for v in "abc"))                  # spread over all three
        self.assertEqual(campaign.pick_variant(template, "Asha@Co1.com"), campaign.pick_variant(template, "asha@co1.com"))
        result = campaign.queue("founder-v3")
        queued = [m for m in store.load("messages")["messages"] if m.get("template") == "founder-v3"]
        self.assertEqual(len(queued), result["queued"])
        for m in queued:
            self.assertEqual(m["variant"], campaign.pick_variant(template, m["to"])["id"])
            expected = next(v for v in template["variants"] if v["id"] == m["variant"])
            self.assertEqual(m["subject"], expected["subject"].format(company=campaign.company_name(
                next(l for l in store.load("leads")["leads"] if l["id"] == m["lead_id"])["company"])))

    def test_job_email_says_the_resume_is_attached(self):
        # Shlok, 2026-11-30: every first email attaches the resume, so the job template says so.
        template = campaign.load("job-apply-v2")
        subject, body = campaign.render(template, {"name": "Neha Jain"}, {"company": "Acme", "title": "Strategy Associate"})
        self.assertIn("My resume is attached.", body)
        self.assertNotIn("on my portfolio", body)
        self.assertEqual(campaign.check(subject, body, "Neha", "Acme"), [])

    def test_one_bounce_stops_cold_email_to_that_company(self):
        # Shlok, 2026-11-29: after a bounce at a company, nobody else there gets a cold email.
        from outreach.messages import bounced_domains
        data = store.load("messages")
        data["messages"] += [
            {"id": "M0002", "lead_id": "L0001", "contact_id": "C1", "to": "asha@co1.com", "kind": "cold",
             "status": "bounced", "sent_at": (now() - timedelta(days=1)).isoformat()},
            {"id": "M0003", "lead_id": "L0009", "contact_id": "C1", "to": "x@gmail.com", "kind": "cold",
             "status": "bounced", "sent_at": (now() - timedelta(days=1)).isoformat()},
            {"id": "M0004", "lead_id": "L0001", "contact_id": "C2", "to": "vikram@co1.com", "kind": "cold",
             "status": "approved", "approved_at": now().isoformat(), "email_status": "verified"},
        ]
        store.save("messages", data)
        self.assertEqual(bounced_domains(data["messages"]), {"co1.com"})  # free-mail never counts
        picked = campaign.targets(campaign.load("founder-v3"), store.load("leads")["leads"], data["messages"], 60)
        self.assertNotIn("co1.com", {c["email"].split("@")[1] for _, c in picked})
        self.assertIn("neha@co2.com", {c["email"] for _, c in picked})
        message, _ = send.pick_next(load_config("settings"), 0)
        self.assertIsNone(message)
        self.assertEqual(store.find(store.load("messages")["messages"], "M0004")["status"], "skipped")

    def test_inbox_scan_reads_the_spam_folder_too(self):
        # A bounce notice Gmail filed under Spam was missed, so follow-ups kept going (mishmashnaturals.com).
        from datetime import date
        from outreach import mailbox
        selected = []

        class FakeImap:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def login(self, *a): pass
            def select(self, folder, readonly=False):
                selected.append(folder)
                return "OK", [b"0"]
            def search(self, *a): return "OK", [b""]

        with patch.object(mailbox, "_imap", lambda box: FakeImap()):
            mailbox.scan_inbox(mailbox.Mailbox("a@x.invalid", "x", "n"), date(2026, 11, 1), set(), set())
        self.assertEqual(selected, ["INBOX", '"[Gmail]/Spam"'])

    def test_connection_failures_are_retried_next_run_but_bounces_are_not(self):
        data = store.load("messages")
        data["messages"] += [
            {"id": "M0002", "lead_id": "L0001", "contact_id": "C1", "to": "asha@co1.com", "kind": "cold",
             "status": "failed", "error": "TimeoutError: timed out"},
            {"id": "M0003", "lead_id": "L0002", "contact_id": "C1", "to": "neha@co2.com", "kind": "cold",
             "status": "failed", "error": "TimeoutError: timed out", "retries": 3},
            {"id": "M0004", "lead_id": "L0004", "contact_id": "C1", "to": "x@co4.com", "kind": "cold", "status": "bounced"},
            {"id": "M0005", "lead_id": "L0004", "contact_id": "C1", "to": "y@co4.com", "kind": "cold",
             "status": "failed", "error": "550 mailbox does not exist"}]
        store.save("messages", data)
        self.assertEqual(campaign.retry_failed(), {"retried": 1})
        by = {m["id"]: m for m in store.load("messages")["messages"]}
        self.assertEqual((by["M0002"]["status"], by["M0002"]["retries"], by["M0002"]["error"]), ("approved", 1, None))
        self.assertEqual(by["M0003"]["status"], "failed")
        self.assertEqual(by["M0004"]["status"], "bounced")
        self.assertEqual(by["M0005"]["status"], "failed")

    def test_only_one_founder_template_is_active(self):
        self.assertFalse(campaign.load("founder-v1").get("active"))
        active = [p.stem for p in (campaign.CONFIG_DIR / "templates").glob("*.toml")
                  if campaign.load(p.stem).get("active") and campaign.load(p.stem).get("audience") == "founders"]
        self.assertEqual(active, ["founder-v3"])          # setUp switches founder-v3 on; the file may have it paused

    def test_queue_targets_every_listed_address_round_robin_and_skips_the_unsafe(self):
        result = campaign.queue("founder-v3")
        messages = [m for m in store.load("messages")["messages"] if m.get("template") == "founder-v3"]
        self.assertEqual([m["to"] for m in messages],
                         ["vikram@co1.com", "neha@co2.com", "asha@co1.com", "hr@co1.com"])  # CEO first, round-robin
        self.assertEqual(result["queued"], 4)
        for m in messages:
            self.assertEqual((m["status"], m["kind"], m["play"]), ("approved", "cold", "template"))
            self.assertIn("approved_by", m)

    def test_daily_top_up_never_passes_per_day_and_stop_pulls_back(self):
        self.assertEqual(campaign.queue("founder-v3", limit=2)["queued"], 2)
        self.assertEqual(campaign.queue("founder-v3", limit=2)["queued"], 0)    # same day: no doubling
        self.assertEqual(campaign.queue("founder-v3", limit=3)["queued"], 1)
        self.assertEqual(campaign.stop("founder-v3")["pulled_back"], 3)
        self.assertFalse([m for m in store.load("messages")["messages"] if m.get("status") == "approved"])

    def test_dry_run_saves_nothing(self):
        self.assertEqual(campaign.queue("founder-v3", dry_run=True)["queued"], 4)
        self.assertEqual(len(store.load("messages")["messages"]), 1)

    def add_old(self, mid, to, status, error):
        data = store.load("messages")
        data["messages"].append({"id": mid, "lead_id": "L0001", "to": to, "kind": "cold", "status": status,
                                 "error": error, "template": "founder-v1", "sent_at": None,
                                 "created_at": now().isoformat()})
        store.save("messages", data)

    def order(self):
        return [m["to"] for m in store.load("messages")["messages"]
                if m.get("template") == "founder-v3" and m["status"] == "approved"]

    def test_never_sent_people_go_to_the_back_and_real_refusals_stay_out(self):
        self.add_old("M0101", "vikram@co1.com", "skipped", "campaign stopped")           # pulled back, never sent
        self.add_old("M0102", "neha@co2.com", "failed",
                     "SMTPServerDisconnected: Connection unexpectedly closed: [Errno 54] Connection reset by peer")
        self.add_old("M0103", "hr@co1.com", "failed", "SMTPRecipientsRefused: 550 5.1.1 no such user")
        campaign.queue("founder-v3")
        self.assertEqual(self.order(), ["asha@co1.com", "vikram@co1.com", "neha@co2.com"])  # both never-sent last; hr@ refused: out

    def test_requeue_reorders_the_day_without_doubling_it(self):
        self.assertEqual(campaign.queue("founder-v3", limit=2)["queued"], 2)
        self.assertEqual(self.order(), ["vikram@co1.com", "neha@co2.com"])
        self.add_old("M0101", "vikram@co1.com", "skipped", "campaign stopped")
        with patch.object(campaign, "load", lambda t: {**campaign.tomllib.load(open(
                campaign.CONFIG_DIR / "templates" / f"{t}.toml", "rb")), "per_day": 2, "active": True}):
            result = campaign.requeue("founder-v3")
            self.assertEqual((result["pulled_back"], result["queued"]["queued"]), (2, 2))
            self.assertEqual(self.order(), ["neha@co2.com", "asha@co1.com"])          # vikram now waits at the back
            self.assertEqual(campaign.queue("founder-v3")["queued"], 0)              # same day: still no doubling

    def test_status_works_for_the_followup_template(self):
        self.assertEqual(campaign.status("followup-v2")["template"], "followup-v2")

    def test_sender_picks_them_up_within_the_founder_cap(self):
        campaign.queue("founder-v3")
        settings = load_config("settings")
        settings["sending"]["speculative_per_day"] = 60
        message, why = send.pick_next(settings, 0)
        self.assertEqual(message["to"], "vikram@co1.com", why)
        store.save("suppression", {"emails": {"vikram@co1.com": {"reason": "asked not to be emailed"}}})
        message, _ = send.pick_next(settings, 0)
        self.assertEqual(message["to"], "neha@co2.com")      # a newly blocked address is skipped at send time


if __name__ == "__main__":
    unittest.main()


class FollowupAndJobTemplateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for target in (patch.object(store, "DATA_DIR", Path(temp.name) / "data"), patch.object(store, "sync", lambda *a, **k: None)):
            target.start()
            self.addCleanup(target.stop)
        self.real_load = campaign.load

    def activate(self, template_id):
        template = dict(self.real_load(template_id), active=True)
        loader = patch.object(campaign, "load", lambda i: template if i == template_id else self.real_load(i))
        loader.start()
        self.addCleanup(loader.stop)

    def sent(self, mid, lead_id, days_ago, kind="cold", contact="C1", to="a@co1.com", **kw):
        return dict(id=mid, lead_id=lead_id, contact_id=contact, to=to, to_name="Asha Rao", kind=kind, subject="Ops at Co1",
                    status="sent", sent_at=(now() - timedelta(days=days_ago)).isoformat(), message_id=f"<{mid}@x>", **kw)

    def test_followups_queue_in_thread_and_stop_on_reply(self):
        self.activate("followup-v2")
        store.save("leads", {"leads": [lead(1, [person("C1", "Asha Rao", "a@co1.com")]),
                                       lead(2, [person("C1", "Ravi K", "r@co2.com")], replied_at="2026-11-18T10:00:00+05:30"),
                                       lead(3, [person("C1", "New One", "n@co3.com")])]})
        store.save("suppression", {"emails": {}})
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 9), self.sent("M0002", "L0002", 9, to="r@co2.com"),
                                             self.sent("M0003", "L0003", 1, to="n@co3.com")]})
        result = campaign.queue_followups("followup-v2")
        self.assertEqual(result["queued"], 1)                         # replied lead and 1-day-old thread skipped
        follow = store.load("messages")["messages"][-1]
        self.assertEqual((follow["kind"], follow["thread_parent"], follow["status"]), ("followup1", "<M0001@x>", "approved"))
        self.assertTrue(follow["subject"].startswith("Re: ") and follow["body"].startswith("Hi Asha,"))
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 0)   # already queued for that person

    def test_agent_followup_draft_is_replaced_but_his_edit_is_kept(self):
        self.activate("followup-v2")
        store.save("leads", {"leads": [lead(1, [person("C1", "Asha Rao", "a@co1.com")]),
                                       lead(2, [person("C1", "Ravi K", "r@co2.com")])]})
        store.save("suppression", {"emails": {}})
        draft = lambda mid, lid, to, **kw: dict(id=mid, lead_id=lid, contact_id="C1", to=to, kind="followup1", status="draft",
                                                created_by="follow-up", subject="Re: x", body="...", **kw)
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 9), self.sent("M0002", "L0002", 9, to="r@co2.com"),
                                             draft("M0003", "L0001", "a@co1.com"),
                                             draft("M0004", "L0002", "r@co2.com", edited_by_shlok=True)]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 1)
        by_id = {m["id"]: m for m in store.load("messages")["messages"]}
        self.assertEqual(by_id["M0003"]["status"], "skipped")
        self.assertEqual(by_id["M0004"]["status"], "draft")          # his edited draft stays for him
        self.assertEqual(by_id["M0005"]["lead_id"], "L0001")

    def test_nameless_contact_is_greeted_like_the_first_email(self):
        self.activate("followup-v2")
        store.save("leads", {"leads": [lead(1, [person("C1", "", "hello@co1.com")]), lead(2, [person("C1", "", "jobs@co2.com")])]})
        store.save("suppression", {"emails": {}})
        first = self.sent("M0001", "L0001", 9, to="hello@co1.com", body="Hi Co1 team,\n\nText\n\nShlok\n")
        second = self.sent("M0002", "L0002", 9, to="jobs@co2.com", body="Hello team,\n\nText\n\nShlok\n")
        first["to_name"] = second["to_name"] = ""
        store.save("messages", {"messages": [first, second]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 2)
        bodies = sorted(m["body"].splitlines()[0] for m in store.load("messages")["messages"] if m.get("template"))
        self.assertEqual(bodies, ["Hi Co1 team,", "Hi there,"])

    def test_no_followup_when_the_first_email_had_a_problem(self):
        # Shlok, 2026-11-29: "the follow-ups shall not be sent if the mail has some problems".
        from outreach.messages import delivery_problem
        a = "a@co1.com"
        ok = [dict(id="M1", to=a, kind="cold", status="sent")]
        self.assertEqual(delivery_problem(ok, a), "")
        ooo = {"subject": "Out of Office Re: role", "snippet": "I am on leave until Monday"}
        self.assertEqual(delivery_problem([dict(ok[0], auto_reply=ooo)], a), "")  # plain out-of-office: waits
        for bad in (dict(ok[0], status="bounced"), dict(ok[0], error="550 5.1.1"),
                    dict(ok[0], auto_reply={"subject": "Automatic reply: role", "snippet": "Thank you for your interest"}),
                    dict(ok[0], auto_reply={"subject": "Re: role", "snippet": "WorkApps is VideoCX.io now. Please email"}),
                    dict(ok[0], auto_reply={"subject": "Out of office", "snippet": "I am no longer with the company"})):
            self.assertTrue(delivery_problem([bad], a), bad)
        # The queue skips it, and an already-approved follow-up is dropped at send time.
        self.activate("followup-v2")
        store.save("leads", {"leads": [lead(1, [person("C1", "Asha Rao", a)])]})
        store.save("suppression", {"emails": {}})
        cold = self.sent("M0001", "L0001", 30)
        cold["auto_reply"] = {"subject": "Automatic reply", "snippet": "Thank you for applying"}
        store.save("messages", {"messages": [cold]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 0)
        data = store.load("messages")
        data["messages"].append(dict(self.sent("M0002", "L0001", 0, kind="followup1"), status="approved",
                                     sent_at=None, approved_at="2026-11-29T09:00:00+05:30", email_status="verified"))
        store.save("messages", data)
        from outreach import send
        from outreach.util import load_config
        self.assertIsNone(send.pick_next(load_config("settings"), 0)[0])
        self.assertEqual(store.find(store.load("messages")["messages"], "M0002")["status"], "skipped")

    def test_at_most_two_followups(self):
        # Shlok, 2026-12-02: at most two follow-ups per person (one from 2026-11-27 to 2026-12-02). There is no third.
        self.activate("followup-v2")
        store.save("leads", {"leads": [lead(1, [person("C1", "Asha Rao", "a@co1.com")])]})
        store.save("suppression", {"emails": {}})
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 30), self.sent("M0002", "L0001", 2, kind="followup1")]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 0)       # 4 working days not yet up
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 30), self.sent("M0002", "L0001", 12, kind="followup1")]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 1)
        second = store.load("messages")["messages"][-1]
        self.assertEqual((second["kind"], second["thread_parent"]), ("followup2", "<M0001@x>"))
        self.assertIn("check back in a few months", second["body"])
        # Once the second has gone out, nothing more is queued for that person, however long they stay quiet.
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 40), self.sent("M0002", "L0001", 30, kind="followup1"),
                                             self.sent("M0003", "L0001", 20, kind="followup2")]})
        self.assertEqual(campaign.queue_followups("followup-v2")["queued"], 0)
        self.assertEqual(len(store.load("messages")["messages"]), 3)

    def test_second_followup_is_skipped_when_the_cap_is_one(self):
        # If the cap goes back to one, a second follow-up approved earlier is skipped at send time, never sent.
        from outreach import send
        settings = load_config("settings")
        settings["followups"] = dict(settings["followups"], max_followups=1)
        store.save("leads", {"leads": [lead(1, [person("C1", "Asha Rao", "a@co1.com")])]})
        store.save("suppression", {"emails": {}})
        store.save("messages", {"messages": [self.sent("M0001", "L0001", 30), self.sent("M0002", "L0001", 12, kind="followup1"),
                                             dict(self.sent("M0003", "L0001", 0, kind="followup2"), status="approved",
                                                  sent_at=None, approved_at="2026-11-27T09:00:00+05:30", email_status="valid")]})
        message, reason = send.pick_next(settings, 0)
        self.assertIsNone(message)
        self.assertEqual(store.find(store.load("messages")["messages"], "M0003")["status"], "skipped")

    def test_old_template_wording_is_refused_as_ai_sounding(self):
        # Replies on 2026-12-02 called the emails AI-written; the stock lines of the retired texts no longer pass.
        lead_ = {"company": "Acme", "title": "Strategy Associate"}
        for template_id, kind in (("founder-v2", ""), ("followup-v1", "followup1"), ("followup-v1", "followup2")):
            _, body = campaign.render(self.real_load(template_id), {"name": "Neha Jain"}, lead_, kind)
            self.assertIn("stock phrase that reads as AI-written", campaign.check("", body, "Neha", "Acme"), template_id)
        for template_id in ("founder-v3", "job-apply-v2"):
            subject, body = campaign.render(self.real_load(template_id), {"name": "Neha Jain"}, lead_)
            self.assertEqual(campaign.check(subject, body, "Neha", "Acme"), [], template_id)

    def test_new_wording_waits_for_his_ok(self):
        # The 2026-12-02 texts are off until Shlok approves them in chat; nothing old is left on in their place.
        for template_id in ("founder-v3", "job-apply-v2", "followup-v2", "founder-v2", "job-apply-v1", "followup-v1"):
            self.assertFalse(self.real_load(template_id).get("active"), template_id)

    def test_inactive_templates_queue_nothing(self):
        for template_id in ("followup-v2", "job-apply-v2"):
            off = dict(self.real_load(template_id), active=False)
            with patch.object(campaign, "load", lambda i, off=off: off):
                runner = campaign.queue_followups if template_id.startswith("followup") else campaign.queue
                self.assertEqual(runner(template_id)["queued"], 0)

    def test_job_template_targets_qualified_unapplied_jobs_once(self):
        self.activate("job-apply-v2")
        job = lambda i, **kw: lead(i, kw.pop("contacts"), type="job", source="linkedin_post", stage=kw.pop("stage", "qualified"),
                                   title="Strategy & Ops (Founder's Office) | Bengaluru", **kw)
        store.save("leads", {"leads": [
            job(1, contacts=[person("C1", "", "careers@co1.com", role="recruiter")]),
            job(2, contacts=[person("C1", "Ravi K", "r@co2.com", role="hiring_manager")], applied_at="2026-11-18T10:00:00+05:30"),
            job(3, contacts=[person("C1", "Mia S", "m@co3.com", role="hiring_manager")], stage="rejected"),
            job(4, contacts=[person("C1", "Om P", "o@co4.com", role="hiring_manager")]),
        ]})
        store.save("suppression", {"emails": {}})
        store.save("messages", {"messages": [self.sent("M0001", "L0004", 2, to="other@co4.com", contact="C9")]})
        campaign.queue("job-apply-v2")
        queued = [m for m in store.load("messages")["messages"] if m.get("template") == "job-apply-v2"]
        self.assertEqual([m["to"] for m in queued], ["careers@co1.com"])     # applied, rejected, already emailed skipped
        self.assertTrue(queued[0]["body"].startswith("Hi there,"))
        self.assertEqual(queued[0]["subject"], "Application: Strategy & Ops (Founder's Office)")
        self.assertFalse(queued[0]["speculative"])

    def test_one_recruiter_hiring_for_two_jobs_gets_one_email(self):
        # 2026-11-30: a Meesho recruiter on two Kirana Club roles was queued twice in one run
        self.activate("job-apply-v2")
        job = lambda i, c: lead(i, c, type="job", source="linkedin_post", stage="qualified", title="Assistant Program Manager")
        store.save("leads", {"leads": [job(1, [person("C1", "Prerna M", "p@meesho.com", role="recruiter")]),
                                       job(2, [person("C1", "Prerna M", "p@meesho.com", role="recruiter")])]})
        store.save("suppression", {"emails": {}})
        store.save("messages", {"messages": []})
        campaign.queue("job-apply-v2")
        queued = [m for m in store.load("messages")["messages"] if m.get("template") == "job-apply-v2"]
        self.assertEqual([m["to"] for m in queued], ["p@meesho.com"])

    def test_sender_never_sends_a_second_first_email_to_one_address(self):
        store.save("messages", {"messages": [
            self.sent("M0001", "L0001", 0, to="p@meesho.com", contact="C1"),
            {"id": "M0002", "lead_id": "L0002", "contact_id": "C1", "to": "p@meesho.com", "kind": "cold",
             "status": "approved", "approved_at": now().isoformat(), "email_status": "verified"}]})
        message, _ = send.pick_next(load_config("settings"), 0)
        self.assertIsNone(message)
        self.assertEqual(store.find(store.load("messages")["messages"], "M0002")["status"], "skipped")


class VerifierRotationTest(unittest.TestCase):
    def test_most_quota_left_goes_first_and_used_up_ones_are_skipped(self):
        from outreach import emailfinder
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(store, "DATA_DIR", Path(temp.name) / "data"), \
                patch.dict("os.environ", {"ZEROBOUNCE_API_KEY": "z", "MAILBOXVALIDATOR_API_KEY": "m"}, clear=False):
            quota = emailfinder.Quota()
            quota.usage[quota._bucket("mailboxvalidator")] = 290        # used up this month
            calls = []
            fake = [(name, (lambda n: lambda e, k: calls.append(n) or "valid")(name)) for name, _ in emailfinder.VERIFIERS]
            with patch.object(emailfinder, "VERIFIERS", fake):
                self.assertEqual(emailfinder.verify("a@b.com", quota), ("valid", "zerobounce"))
            self.assertEqual(calls, ["zerobounce"])


class ResearchRuleTests(unittest.TestCase):
    def test_reject_only_for_one_to_three_years_is_refused(self):
        from outreach import research
        lead = {"id": "L0001", "title": "Product Manager", "type": "job", "score": {"rules": 60}}
        posting = "Product Manager. Requirements: 2-4 years of experience. Bengaluru."
        base = {"decision": "reject", "years_asked": 2, "research_score": 40, "pay": {"basis": "unknown"},
                "fit_notes": "x", "headline": "x" * 40}
        wrong = dict(base, reject_reason="Asks 2-4 years; Shlok has 1.3 years.")
        self.assertTrue(any("within the 3-year limit" in p for p in research.check(wrong, lead, posting, "", {}, [])))
        fine = dict(base, reject_reason="Based in Gurugram, onsite only.")
        self.assertFalse(any("within the 3-year limit" in p for p in research.check(fine, lead, posting, "", {}, [])))
        over = dict(base, years_asked=5, reject_reason="Asks 5+ years of experience.")
        self.assertFalse(any("within the 3-year limit" in p for p in research.check(over, lead, posting, "", {}, [])))
