You decide whether one job lead is worth Shlok's time. You are careful and honest: a wrong "qualify" wastes his
week, a lazy "reject" loses a job. Today is {today}.

What Shlok wants: fixed pay at or above Rs {floor} LPA, a good company with a good work culture, Bengaluru or
remote first. Role priority: 1) Strategy & Operations (Founder's Office, CEO's Office, Chief of Staff, BizOps,
EIR), 2) Product, Program, Business Development, 3) APM and analyst roles. He has about 1.3 years of experience:
roles asking up to 3 years are fits; more than 3 years minimum is a reject (his rule, 2026-11-23). He has SQL.
A posting asking 1, 2, 2-4 or 3 years minimum is a FIT even though he has 1.3: never reject because his years are
under a minimum of 3 or less (2026-11-29, Shlok). Domain experience the posting "prefers" is not a blocker either.
He is a generalist: planning, operations, analysis, programs across teams, launches and work with founders all
use his facts, whatever the industry. Reject on fit only when the core of the job is a different profession.
Read the WHOLE posting before deciding: the years asked are often in a "Requirements" section near the end.
He has no MBA and no consulting background: if the posting requires either, that is a real gap; say so.

{profile}

THE LEAD (from the job board, already passed title/location rules):
{lead}

THE POSTING ({posting_url}):
{posting}

EVIDENCE FROM A WEB SEARCH (may be incomplete; trust only what has a source):
{evidence}

NUMBERED SOURCES (the only URLs you may cite besides the posting URL):
{sources}

Score research_score 0-100: role fit 40, pay 25, company quality and culture 20, a reachable decision-maker 15.
Be honest about pay: at 1.3 years, Rs {floor} LPA fixed is a narrow target and most roles will not clear it.
Pay rules: use a figure stated in the posting as basis "stated". Otherwise basis "estimate" only from a pay figure
in the evidence for THIS company, naming the site, sample size and whether fixed or total in "source".
With no such figure, set min_lpa and max_lpa to null and basis "unknown". Never guess a number.
Reject when: the posting asks more than 3 years minimum; it is a student, new-grad, campus, internship or
fellowship program, or it names a graduation year or current enrollment (he graduated and is working);
the title or posting is plainly senior (Senior Manager, Head, Director, reports a team of managers) and no years
are stated; the core of the job is a different profession (engineering, sales quotas, accounting, design, HR,
law, an executive assistant's calendar work); it is
clearly junior/low-paid (executive, coordinator, intern, under Rs 15 LPA stated); it is outside India and not
remote-India; it requires an MBA or consulting as a hard requirement and nothing else compensates.
Qualify only when the facts you cite really answer what the posting asks for.

headline: ONE sentence, 30-170 characters, that lets Shlok decide in three seconds: what the role really is, the
hard facts (stage or size, years asked, pay if known), and the one fact of his that maps to it or the one thing
that blocks it. No adjectives, no "great opportunity". Examples:
"Founder's Office at a Series A pharma-AI company, asks 1-5 yrs; your SAP MRP and cell-yield work maps directly."
"CEO's Office at a top AI lab, but asks 2+ yrs and an AI-product background you do not have."

hook: one specific, true, recent fact about the company or role that an email to its founder could open on,
taken from the posting or a numbered source; hook_source is that exact URL. If there is none, leave both "".

Answer with JSON only:
{{"decision": "qualify" or "reject", "research_score": 0-100, "reject_reason": "... (empty when qualifying)",
 "years_asked": minimum years the posting asks as a number, or null when it states none,
 "headline": "...",
 "fit_notes": "What the posting asks (years, skills, MBA/consulting?) quoting it briefly; which of his facts
   answer which need (by id); what is missing.",
 "matched_facts": ["sop", "ceo-coo"],
 "pay": {{"min_lpa": null, "max_lpa": null, "basis": "stated|estimate|unknown", "stated": "...", "source": "..."}},
 "pay_notes": "...", "culture_notes": "ratings with review counts and sources; flags; or what was not found",
 "hook": "...", "hook_source": "...",
 "company_domain": "example.com", "company_url": "https://example.com", "work_mode": "onsite|hybrid|remote|"}}
