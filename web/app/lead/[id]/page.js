import Link from 'next/link';
import { notFound } from 'next/navigation';
import InMailNote from '@/components/InMailNote';
import JobActions from '@/components/JobActions';
import MessageCard from '@/components/MessageCard';
import TopBar from '@/components/TopBar';
import { requireSignIn } from '@/lib/auth';
import { loadBoard } from '@/lib/data';
import { read, sendingMode } from '@/lib/store';
import { EMAIL_BADGE, SOURCE_LABEL, displayStatus, formatDate } from '@/lib/status';
import { TRACKS, trackOf } from '@/lib/tracks';

export const dynamic = 'force-dynamic';

// The apply screen (Shlok, 2026-11-23 and 2026-11-29): open the application, the resume tailored to this job,
// the email (he prefers email), the people to InMail with one note, why it fits, the posting.
// Cover notes, application answers, notes and the connections search were removed.
const ROLE_ORDER = ['hiring_manager', 'team_lead', 'recruiter', 'founder', 'employee'];
const isUrl = (value) => /^https?:\/\//.test(value || '');

async function findLead(id) {
  const { leads, messages } = await loadBoard();
  const lead = leads.find((item) => item.id === id);
  if (lead) return { lead, leads };
  const full = (await read('leads')).leads || [];  // not on the board (rejected or unresearched): read the full file
  const found = full.find((item) => item.id === id);
  if (!found) return { lead: null, leads };
  const mine = messages.filter((m) => m.lead_id === id);
  return { lead: { ...found, messages: mine, status: displayStatus(found, mine) }, leads };
}

export default async function LeadPage({ params }) {
  await requireSignIn();
  const { id } = await params;
  const [{ lead, leads }, mode] = await Promise.all([findLead(id), sendingMode()]);
  if (!lead) notFound();
  const toApprove = leads.reduce((sum, item) => sum + item.messages.filter((m) => m.status === 'draft').length, 0);
  const track = TRACKS[trackOf(lead)];
  const messages = [...lead.messages].sort((a, b) => (a.created_at < b.created_at ? -1 : 1));
  const contactById = Object.fromEntries((lead.contacts || []).map((c) => [c.id, c]));
  const people = (lead.contacts || []).filter((c) => isUrl(c.linkedin_url))
    .sort((a, b) => ROLE_ORDER.indexOf(a.role_type) - ROLE_ORDER.indexOf(b.role_type));
  const isJob = lead.type === 'job';
  const experience = lead.exp_min != null ? `Asks ${lead.exp_min}${lead.exp_max ? `–${lead.exp_max}` : '+'} years` : 'Experience not stated';

  return (
    <>
      <TopBar current={track.href} toApprove={toApprove} />
      <main>
        <Link href={track.href} className="back">← {track.label}</Link>
        <div className="page-head" style={{ paddingTop: 18 }}>
          <h1>{lead.title}</h1>
          <p><strong>{lead.company}</strong>{lead.company_note ? ` · ${lead.company_note}` : ''}</p>
          {lead.research?.headline ? <p style={{ color: 'var(--ink)', fontSize: 16 }}>{lead.research.headline}</p> : null}
          <p className="chips-line">
            {isJob ? <span className="tag">{experience}</span> : null}
            <span className="tag">{lead.location || 'Location not stated'}{lead.work_mode ? ` · ${lead.work_mode}` : ''}</span>
            {lead.pay?.stated ? <span className="tag">{lead.pay.stated}</span> : null}
            {lead.posted_at ? <span className="tag">Posted {formatDate(lead.posted_at)}</span> : null}
            {isUrl(lead.source_url) ? <a className="tag link" href={lead.source_url} target="_blank" rel="noreferrer">{SOURCE_LABEL[lead.source] || lead.source}</a> : null}
            {lead.open === false ? <span className="tag warn-tag">Posting closed</span> : null}
          </p>
        </div>

        {isJob ? (
          <section className="section">
            <JobActions lead={{ id: lead.id, apply_url: isUrl(lead.apply_url) ? lead.apply_url : '', applied_at: lead.applied_at,
              outcome: lead.outcome, stage: lead.stage }} />
          </section>
        ) : null}

        {isJob ? (
          <section className="section">
            <h2 className="section-label">Your resume for this job</h2>
            {lead.resume ? (
              <>
                <p className="prose">ATS match <strong>{lead.resume.score}</strong> (base resume {lead.resume.base_score}).
                  {' '}Nothing on it that your resume does not already say. The first email about this job carries this PDF.</p>
                {lead.resume.change_list?.length ? (
                  <>
                    <p className="muted">What changed from your base resume:</p>
                    <ul className="prose">{lead.resume.change_list.map((c) => <li key={c}>{c}</li>)}</ul>
                  </>
                ) : (
                  <p className="muted">{lead.resume.changes} bullet{lead.resume.changes === 1 ? '' : 's'} reworded in this job&apos;s words.</p>
                )}
                <div className="button-row">
                  <a className="button primary" href={`/resume/${lead.id}?download`}>Download PDF</a>
                  <a className="button" href={`/resume/${lead.id}`} target="_blank" rel="noreferrer">View</a>
                </div>
                {lead.resume.missing?.length ? (
                  <p className="muted">Asked for but not on your resume: {lead.resume.missing.join(', ')}.</p>
                ) : null}
              </>
            ) : <p className="muted">Not tailored yet: the worker tailors the best-scored jobs five times a day.</p>}
          </section>
        ) : null}

        {messages.length > 0 ? (
          <section className="section">
            <h2 id="emails" className="section-label">Emails<span className="n">{messages.length}</span></h2>
            {messages.map((message) => (
              <MessageCard key={`${message.id}-${message.status}`} message={message} mode={mode}
                emailBadge={EMAIL_BADGE[contactById[message.contact_id]?.email_status || message.email_status]} />
            ))}
          </section>
        ) : null}

        <section className="section">
          <h2 className="section-label">People to message on LinkedIn<span className="n">{people.length}</span></h2>
          <InMailNote people={people} note={lead.inmail} />
        </section>

        {lead.research?.fit_notes ? (
          <section className="section">
            <h2 className="section-label">Why it fits</h2>
            <p className="prose">{lead.research.fit_notes}</p>
            {lead.research?.pay_notes ? <p className="prose"><strong>Pay:</strong> {lead.research.pay_notes}</p> : null}
          </section>
        ) : null}

        {lead.jd ? (
          <section className="section">
            <h2 className="section-label">Job description</h2>
            <p className="prose" style={{ whiteSpace: 'pre-wrap' }}>{lead.jd}</p>
          </section>
        ) : null}
      </main>
    </>
  );
}
