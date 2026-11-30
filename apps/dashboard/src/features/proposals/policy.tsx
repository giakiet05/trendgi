import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Save } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { proposalApi } from '../../data/proposal-api';
import type { ExpiryAction, KeywordPolicy, KeywordPolicyInput } from '../../data/contracts';
import { Button, ErrorBox, Field, Notice, Panel, QueryState } from '../../components/ui';

/** Numeric policy fields with their labels and bounds (the server validates the same ranges). */
const numberFields: { key: keyof KeywordPolicyInput; label: string; hint: string; min: number; max: number }[] = [
  { key: 'proposal_ttl_hours', label: 'Proposal expires after (hours)', hint: 'A pending proposal left undecided this long expires.', min: 1, max: 720 },
  { key: 'keyword_ttl_days', label: 'Topic keyword lives (days)', hint: 'Counted from approval or the last re-enable.', min: 1, max: 90 },
  { key: 'keyword_after_topic_inactive_hours', label: 'Stop after topic inactive (hours)', hint: 'Counted from when the topic left ACTIVE.', min: 0, max: 720 },
  { key: 'keyword_max_empty_crawls', label: 'Empty crawls in a row', hint: 'Crawls that pulled nothing into the keyword’s topic.', min: 1, max: 100 },
  { key: 'delete_after_days', label: 'Delete after (days)', hint: 'Only with the Delete action; waits after the keyword stops.', min: 0, max: 365 },
  { key: 'max_keywords_per_topic', label: 'Active keywords per topic', hint: 'Approving one more replaces the oldest of that topic.', min: 1, max: 20 },
  { key: 'max_topic_keywords', label: 'Active topic keywords in total', hint: 'Approvals beyond this are refused.', min: 1, max: 1000 },
];

/**
 * Strip revision metadata from a stored policy.
 *
 * @param policy Policy read from the server.
 * @returns The editable fields only.
 */
export function policyInput(policy: KeywordPolicy): KeywordPolicyInput {
  return { proposal_ttl_hours: policy.proposal_ttl_hours, expire_proposals_when_topic_inactive: policy.expire_proposals_when_topic_inactive,
    keyword_ttl_days: policy.keyword_ttl_days, keyword_after_topic_inactive_hours: policy.keyword_after_topic_inactive_hours,
    keyword_max_empty_crawls: policy.keyword_max_empty_crawls, action: policy.action, delete_after_days: policy.delete_after_days,
    max_keywords_per_topic: policy.max_keywords_per_topic, max_topic_keywords: policy.max_topic_keywords, sweep_enabled: policy.sweep_enabled };
}

/** Admin form for the keyword expiry policy; the server sweeps every 15 minutes with the saved values. */
export function KeywordPolicyPanel() {
  const { mode } = usePreferences(), client = useQueryClient();
  const query = useQuery({ queryKey: ['keyword-policy', mode], queryFn: ({ signal }) => proposalApi(mode).policy(signal) });
  const [draft, setDraft] = useState<KeywordPolicyInput | null>(null), [saved, setSaved] = useState(false);
  useEffect(() => { if (query.data) setDraft(policyInput(query.data)); }, [query.data]);
  const save = useMutation({ mutationFn: () => proposalApi(mode).updatePolicy(draft!, query.data!.revision),
    onSuccess: () => { setSaved(true); void client.invalidateQueries({ queryKey: ['keyword-policy', mode] }); } });
  const set = (patch: Partial<KeywordPolicyInput>) => { setSaved(false); setDraft(current => current && { ...current, ...patch }); };
  return <Panel title="Expiry policy" description="Pending proposals and topic keywords expire automatically so old events stop using crawl time. Disabled keywords keep their record; re-enable one to restart its time to live.">
    <QueryState query={query}>{draft && <form onSubmit={event => { event.preventDefault(); save.mutate(); }}>
      <div className="form-grid">
        {numberFields.map(field => <Field key={field.key} label={field.label} hint={field.hint}>
          <input type="number" min={field.min} max={field.max} required value={draft[field.key] as number}
            onChange={event => set({ [field.key]: Number(event.target.value) } as Partial<KeywordPolicyInput>)}/>
        </Field>)}
        <Field label="Action when a keyword expires" hint="Notify only flags it; Disable stops crawling; Delete also removes it later.">
          <select value={draft.action} onChange={event => set({ action: event.target.value as ExpiryAction })}>
            <option value="NOTIFY">Notify</option><option value="DISABLE">Disable</option><option value="DELETE">Delete</option>
          </select>
        </Field>
      </div>
      <label className="check-field"><input type="checkbox" checked={draft.expire_proposals_when_topic_inactive}
        onChange={event => set({ expire_proposals_when_topic_inactive: event.target.checked })}/><span>Expire pending proposals when their topic is no longer active</span></label>
      <label className="check-field"><input type="checkbox" checked={draft.sweep_enabled}
        onChange={event => set({ sweep_enabled: event.target.checked })}/><span>Run the expiry sweep</span></label>
      {saved && <Notice success>Policy saved.</Notice>}
      <ErrorBox error={save.error}/>
      <div className="form-actions"><Button type="submit" busy={save.isPending}><Save size={15}/>Save policy</Button></div>
    </form>}</QueryState>
  </Panel>;
}
