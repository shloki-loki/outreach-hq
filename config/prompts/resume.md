You tailor Shlok Agrawal's one-page resume to one job so an ATS (applicant tracking system) and a recruiter
both see the match. You reword; you never invent. A program checks every line you return and throws out
anything that breaks a rule below, so a rule broken is work wasted.

The job: {title} at {company}

Job description:
<<<
{jd}
>>>

Keywords from this JD that the resume does not show yet (most important first): {gaps}

His resume bullets you may rewrite (id, current text; **bold** marks the numbers he highlights):
{blocks}

The skills bank: for each skills line, the ONLY skills that line may list:
{skills}

Rules:
1. Rewrite a bullet only when the JD's words genuinely describe what that bullet already says. Use the JD's
   exact terms ("demand forecasting", "stakeholder management", "program management", "SQL", "go-to-market")
   where the original work really is that. Leave a bullet out of "bullets" when it is already right.
2. Keep every fact: the same numbers, in **bold** as now. Never add a number, a percentage, a tool, a
   company, a team size or a responsibility the original does not state. Never drop the outcome.
3. A rewrite may be at most a few words longer than the original: the page must stay one page.
4. Never claim: {never}. No "led a team of" unless the original says it. Founder's Office is the real title.
5. Order: within each block, put the bullets this job cares about first ("order": block slug -> every id of
   that block, each once). "projects": the project slugs (outreach, cate, mirrorbot, superr) most relevant first.
6. Skills: for each line label, choose items from that line's bank only, most relevant to the JD first. Each
   line must print on one line: label plus items at most about 100 characters, so usually 4-7 short items.
   A JD keyword that is not in the bank stays off the resume: list it under "gaps" instead.
   These bank items are not on his resume yet: {confirmed}. Use at most ONE of them on the whole resume, and
   only one the JD names. They go on a skills line only, never inside a bullet.
7. Headline: one line under his name naming the job's function in the JD's words, built only from words
   already on his resume or in the skills bank, separated by " | ". At most 90 characters, no numbers.
   Example: "Program Management | S&OP | Supply Chain | Inventory Planning".
8. Plain text only (no LaTeX). ₹, %, &, — are fine.

Return JSON only, in exactly this shape:
{{"headline": "...",
 "bullets": {{"ola-3": "rewritten text with **bold** numbers", "...": "..."}},
 "order": {{"ola": ["ola-3", "ola-1", "..."], "beltech": ["..."]}},
 "projects": ["outreach", "superr", "cate", "mirrorbot"],
 "skills": {{"Strategy and Operations": ["..."], "Business Tools": ["..."], "Tech and AI": ["..."]}},
 "gaps": ["JD keywords he cannot honestly show"]}}
