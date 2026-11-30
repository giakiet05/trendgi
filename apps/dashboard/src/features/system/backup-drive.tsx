import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Cloud, CloudOff, RefreshCw } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Badge, Button, ErrorBox, Modal, Notice, Panel, QueryState } from '../../components/ui';
import { backupApi, type DriveView } from '../../data/backup-api';
import { bytes, date } from '../../lib/format';

/** Query key outside ['backup', …]: backup events refetch those, and every Drive status call runs `rclone about`. */
export const driveQueryKey = (mode: string) => ['backup-drive', mode];

/** Messages for the `drive_error` the OAuth callback appends to the page URL. */
export const driveErrorMessages: Record<string, string> = {
  expired: 'The connection attempt expired or was started by another account. Start it again.',
  busy: 'A backup or restore run was active, so the token was not stored. Connect again when the run ends.',
  unsupported: 'This server cannot connect Google Drive: the backup remote is not a Drive remote or no OAuth client is configured.',
  failed: 'Google Drive could not be connected. The server log has the details.',
  consent_access_denied: 'The Google consent was cancelled, so nothing changed.',
};

/**
 * Google Drive connection of the backup remote (ADR-0032): account, connection time, quota and problems,
 * with Connect, Reconnect and Disconnect for admins.
 *
 * @param admin Whether the viewer may change the connection.
 */
export function DrivePanel({ admin }: { admin: boolean }) {
  const { mode } = usePreferences();
  const drive = useQuery({ queryKey: driveQueryKey(mode), queryFn: ({ signal }) => backupApi(mode).drive(signal), retry: false, staleTime: 60_000 });
  return <Panel title="Backup storage" description="Where backups go and the Google account that holds them."
    action={<Button variant="secondary" busy={drive.isFetching} onClick={() => { void drive.refetch(); }}><RefreshCw size={14}/>Check</Button>}>
    <QueryState query={drive}>{drive.data && <DriveDetails view={drive.data} admin={admin}/>}</QueryState>
  </Panel>;
}

/** Body of the panel for one status. */
function DriveDetails({ view, admin }: { view: DriveView; admin: boolean }) {
  const { status } = view;
  if (status.kind === 'local') return <p className="body-copy">Backups go to the folder <code>{status.remote}</code> on the backup worker (local stack or an attached disk). Google Drive is not used; set <code>BACKUP_REMOTE=gdrive:&lt;folder&gt;</code> to use it.</p>;
  if (status.kind === 'other') return <p className="body-copy">Backups go to the rclone remote <code>{status.remote}</code>, which is not Google Drive. It is configured by hand in the backup worker's rclone configuration.</p>;
  if (!status.configured) return <>
    <p className="body-copy"><Badge value="DEGRADED">Not connected</Badge> No Google account is connected, so backups to <code>{status.remote}</code> fail until one is.</p>
    <ConnectHelp view={view} admin={admin}/>
  </>;
  const quota = status.quota, used = quota?.used_bytes ?? null, total = quota?.total_bytes ?? null;
  return <>
    {status.problem === 'TOKEN_INVALID' && <Notice>Google refused the stored token (revoked or expired). Reconnect to resume backups.</Notice>}
    {status.problem === 'REMOTE_UNREACHABLE' && <Notice>The backup worker could not reach Google Drive just now. Backups may fail until it can; check the backup worker's network.</Notice>}
    <dl className="definition-list">
      <dt>Status</dt><dd>{status.problem ? <Badge value="FAILED">Problem</Badge> : <Badge value="HEALTHY">Connected</Badge>}</dd>
      <dt>Account</dt><dd>{status.email || <span className="muted">Unknown: connected with <code>rclone config</code>. Reconnect here to record it.</span>}</dd>
      {status.connected_at && <><dt>Connected</dt><dd>{date(status.connected_at)}{status.connected_by ? ` by ${status.connected_by}` : ''}</dd></>}
      <dt>Folder</dt><dd><code>{status.remote}</code></dd>
      {quota && <><dt>Drive storage</dt><dd>{used !== null && total !== null ? `${bytes(used)} of ${bytes(total)} used, ${bytes(quota.free_bytes)} free` : `${bytes(used)} used`}</dd></>}
    </dl>
    {used !== null && total !== null && total > 0 && <div className="quota-bar" role="meter" aria-label="Drive storage used" aria-valuemin={0} aria-valuemax={total} aria-valuenow={used}><span style={{ width: `${Math.min(100, used * 100 / total)}%` }}/></div>}
    <ConnectHelp view={view} admin={admin} connected/>
  </>;
}

/** Connect or reconnect and disconnect buttons, or how to enable them when the server has no OAuth client. */
function ConnectHelp({ view, admin, connected = false }: { view: DriveView; admin: boolean; connected?: boolean }) {
  const { mode } = usePreferences(), client = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const connect = useMutation({ mutationFn: () => backupApi(mode).connectDrive(), onSuccess: ({ url }) => { window.location.assign(url); } });
  const disconnect = useMutation({
    mutationFn: () => backupApi(mode).disconnectDrive(),
    onSuccess: next => { client.setQueryData(driveQueryKey(mode), next); setConfirming(false); },
  });
  if (!admin) return null;
  if (!view.connect_enabled) return <p className="muted text-sm">Connecting from the dashboard needs an OAuth client on the server (<code>BACKUP_DRIVE_CLIENT_ID</code> or the sign-in client) and <code>AUTH_PUBLIC_URL</code>. Until then use <code>rclone config</code> in the backup worker container (docs/backup-runbook.md).</p>;
  return <>
    <ErrorBox error={connect.error}/>
    <div className="drive-actions">
      <p className="muted text-xs">Google asks for access to the files this app creates only (drive.file). The token stays in the backup worker's rclone configuration, never in MongoDB.</p>
      <div className="form-actions">
        {connected && <Button variant="secondary" onClick={() => setConfirming(true)}><CloudOff size={15}/>Disconnect</Button>}
        <Button busy={connect.isPending} onClick={() => connect.mutate()}><Cloud size={15}/>{connected ? 'Reconnect Google Drive' : 'Connect Google Drive'}</Button>
      </div>
    </div>
    {confirming && <Modal open onOpenChange={value => { if (!value && !disconnect.isPending) setConfirming(false); }} title="Disconnect Google Drive" description="Backups stop until an account is connected again.">
      <p className="body-copy">The token is removed from the backup worker and revoked at Google. Backups already on Drive stay there.</p>
      <ErrorBox error={disconnect.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={disconnect.isPending} onClick={() => setConfirming(false)}>Cancel</Button>
        <Button variant="danger" busy={disconnect.isPending} onClick={() => disconnect.mutate()}><CloudOff size={15}/>Disconnect</Button></div>
    </Modal>}
  </>;
}
