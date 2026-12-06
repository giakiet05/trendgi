import { PageHeading, Panel } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Date the policy text last changed; update it with every edit. */
export const PRIVACY_UPDATED = '2026-11-30';

/**
 * Public privacy policy of the Socitrend deployment, linked from the Google OAuth consent screen
 * (ADR-0032 needs the app in production, and Google asks for a policy link before publishing).
 * It must stay reachable without signing in, see `pageAccess`.
 */
export function PrivacyPage() {
  const t = useT();
  return <>
    <PageHeading title="Privacy policy" description={t('Socitrend · last updated {date}', { date: PRIVACY_UPDATED })}/>
    <Panel title="What Socitrend is">
      <p className="body-copy">{t('Socitrend is a thesis project that detects trends in public social media posts. This dashboard shows the detected trends and lets the operators of this deployment run the system.')}</p>
    </Panel>
    <Panel title="Google sign-in">
      <ul className="body-copy">
        <li>{t('Signing in with Google gives the dashboard your email address, whether Google verified it, and your profile picture URL.')}</li>
        <li>{t('Only emails an administrator added to the access list can sign in. The email is kept on that list and in your sign-in session; the picture URL is kept in the session to show your avatar.')}</li>
        <li>{t('The session ends when you sign out or when it expires. The browser keeps one session cookie for it.')}</li>
      </ul>
    </Panel>
    <Panel title="Google Drive">
      <ul className="body-copy">
        <li>{t('An administrator may connect a Google Drive account so the system can store its database backups there.')}</li>
        <li>{t('The access asked for is')} <code>drive.file</code>: {t('the app sees and changes only the files it creates itself, never other files in that Drive.')}</li>
        <li>{t("The access token is kept only in the server's backup configuration. It is never stored in the database, written to logs or shared.")}</li>
        <li>{t('Disconnecting from the Backup page deletes the token and revokes it at Google. You can also remove the access at any time in your Google account settings.')}</li>
      </ul>
    </Panel>
    <Panel title="Public posts">
      <p className="body-copy">{t('The system collects publicly available posts and their public metadata from social platforms to detect trends. It does not collect private messages.')}</p>
    </Panel>
    <Panel title="Sharing">
      <p className="body-copy">{t('Data is not sold or shared with third parties. It is used only to run this deployment and for the research of the thesis. Contact the administrator who invited you to ask about or remove your data.')}</p>
    </Panel>
  </>;
}
