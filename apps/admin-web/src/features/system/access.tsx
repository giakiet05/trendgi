import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { Badge, Button, Empty, ErrorBox, Field, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { accessApi, signInHref, useAuth, type Role } from '../../data/auth-api';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/**
 * Access tab (plan v0.8 section 3.15): which emails may sign in and with which role.
 * The bootstrap admin from AUTH_BOOTSTRAP_ADMIN_EMAIL is listed but cannot be changed, so nobody is locked out.
 */
export function AccessPage() {
  const t = useT(), client = useQueryClient(), { principal } = useAuth();
  const users = useQuery({ queryKey: ['auth', 'access'], queryFn: ({ signal }) => accessApi.list(signal) });
  const [email, setEmail] = useState(''), [role, setRole] = useState<Role>('VIEWER'), [formError, setFormError] = useState<string | null>(null);
  const refresh = () => { void client.invalidateQueries({ queryKey: ['auth', 'access'] }); };
  const save = useMutation({ mutationFn: ({ email, role }: { email: string; role: Role }) => accessApi.save(email, role), onSuccess: () => { setEmail(''); refresh(); } });
  const remove = useMutation({ mutationFn: (email: string) => accessApi.remove(email), onSuccess: refresh });
  function add() {
    if (!/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(email.trim())) { setFormError(t('Enter a plain email address.')); return; }
    setFormError(null);
    save.mutate({ email: email.trim().toLowerCase(), role });
  }
  return <>
    <PageHeading title="Access" description="Emails allowed to sign in with Google. Viewers read every page; admins also control scrapers, runs, configuration, backups and this list."/>
    {principal?.kind === 'dev' && <Notice>{t('Sign-in is off on this server (AUTH_MODE=off). The list is kept for when sign-in is turned on.')}</Notice>}
    <Panel title="Add an email">
      <div className="form-grid">
        <Field label="Email"><input id="access-email" type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="name@example.org"/></Field>
        <Field label="Role"><select id="access-role" value={role} onChange={e => setRole(e.target.value as Role)}><option value="VIEWER">{t('Viewer')}</option><option value="ADMIN">{t('Admin')}</option></select></Field>
      </div>
      {formError && <Notice>{formError}</Notice>}
      <ErrorBox error={save.error}/>
      <div className="form-actions"><Button busy={save.isPending} onClick={add}><Plus size={15}/>{t('Add')}</Button></div>
    </Panel>
    <Panel title="Allowed emails">
      <ErrorBox error={remove.error}/>
      <QueryState query={users}>{users.data && (users.data.length ? <div className="table-wrap"><table><thead><tr><th>{t('Email')}</th><th>{t('Role')}</th><th>{t('Added')}</th><th><span className="sr-only">{t('Actions')}</span></th></tr></thead><tbody>
        {users.data.map(user => <tr key={user.email}>
          <td><strong>{user.email}</strong>{user.bootstrap && <small className="block muted">{t('From AUTH_BOOTSTRAP_ADMIN_EMAIL, always admin')}</small>}</td>
          <td>{user.bootstrap ? <Badge value="ADMIN">{t('Admin')}</Badge>
            : <select aria-label={`Role of ${user.email}`} value={user.role} disabled={save.isPending} onChange={e => save.mutate({ email: user.email, role: e.target.value as Role })}><option value="VIEWER">{t('Viewer')}</option><option value="ADMIN">{t('Admin')}</option></select>}</td>
          <td className="muted nowrap">{user.bootstrap ? '—' : <>{date(user.created_at)}{user.added_by && <small className="block">{t('by')} {user.added_by}</small>}</>}</td>
          <td>{!user.bootstrap && <Button variant="secondary" disabled={remove.isPending || user.email === principal?.email}
            title={t(user.email === principal?.email ? 'You cannot remove yourself' : "Remove and end this email's sessions")}
            onClick={() => { if (window.confirm(t('Remove {email}? Their sessions end at once.', { email: user.email }))) remove.mutate(user.email); }}><Trash2 size={15}/>{t('Remove')}</Button>}</td>
        </tr>)}
      </tbody></table></div> : <Empty title="No emails yet" description="Only the bootstrap admin can sign in until you add emails."/>)}</QueryState>
    </Panel>
  </>;
}

/** Shown in place of a page the visitor may not open; explains why and offers sign-in. */
export function AccessRequired({ signedIn, path }: { signedIn: boolean; path: string }) {
  const t = useT();
  return <Empty title={signedIn ? 'Admin only' : 'Sign in to open this page'}
    description={signedIn ? 'Your role is Viewer. Ask an admin to change your role in System → Access.' : 'Trend pages are public; collection, processing and system pages need a listed Google account.'}
    action={signedIn ? undefined : <a className="button primary" href={signInHref(path)}>{t('Sign in with Google')}</a>}/>;
}

/** Reasons the server sends back to `/login?error=` after a refused sign-in. */
const reasons: Record<string, string> = {
  not_allowed: 'This Google account is not on the access list. Ask an admin to add it.',
  email_not_verified: 'Google has not verified this account\'s email.',
  expired: 'The sign-in took too long. Try again.',
  failed: 'Sign-in failed. Try again; if it keeps failing, check the server log.',
};

/** Landing page after a refused sign-in, and a direct sign-in entry point. */
export function LoginPage() {
  const t = useT(), error = new URLSearchParams(window.location.search).get('error');
  const message = error ? reasons[error] ?? (error.startsWith('provider_') ? 'Google cancelled the sign-in.' : reasons.failed) : null;
  return <div className="fatal-error">
    <h1>{t('Sign in to Trend Gì Admin')}</h1>
    {message && <Notice>{t(message)}</Notice>}
    <p>{t('Use a Google account an admin has added to the access list. Trend pages stay open without signing in.')}</p>
    <div className="row-actions"><a className="button primary" href={signInHref('/admin')}>{t('Sign in with Google')}</a><a className="text-link" href="/admin">{t('Back to overview')}</a><a className="text-link" href="/privacy">{t('Privacy policy')}</a></div>
  </div>;
}
