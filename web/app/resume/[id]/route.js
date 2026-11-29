// The resume tailored to one job (outreach/resume.py), downloaded from the apply screen.
import { isSignedIn } from '@/lib/auth';
import { readFile } from '@/lib/store';

export const dynamic = 'force-dynamic';

export async function GET(request, { params }) {
  if (!(await isSignedIn())) return new Response('Sign in first.', { status: 401 });
  const { id } = await params;
  if (!/^[\w-]+$/.test(id)) return new Response('Not found.', { status: 404 });
  const pdf = await readFile(`resumes/${id}.pdf`);
  if (!pdf) return new Response('No tailored resume for this job yet.', { status: 404 });
  const download = new URL(request.url).searchParams.has('download');
  return new Response(pdf, {
    headers: {
      'Content-Type': 'application/pdf',
      'Content-Disposition': `${download ? 'attachment' : 'inline'}; filename="Shlok_Agrawal_Resume.pdf"`,
      'Cache-Control': 'private, no-store',
    },
  });
}
