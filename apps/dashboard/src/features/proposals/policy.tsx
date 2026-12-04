import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Save } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { proposalApi } from '../../data/proposal-api';
import { keywordSources, sourceNames, type ExpiryAction, type KeywordPolicy, type KeywordPolicyInput, type KeywordSource } from '../../data/contracts';
import { Button, ErrorBox, Field, Notice, Panel, QueryState } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Required numeric policy fields with their labels and bounds (the server validates the same ranges). */
const numberFields: {
  key: Exclude<
    keyof KeywordPolicyInput,
    | 'action'
    | 'expire_proposals_when_topic_inactive'
    | 'sweep_enabled'
    | 'user_keyword_default_ttl_hours'
    | 'auto_approve'
    | 'auto_approve_min_score'
    | 'auto_approve_sources'
  >;
  label: string;
  hint: string;
  min: number;
  max: number;
}[] = [
  { key: 'proposal_ttl_hours', label: 'Proposal TTL (hours)', hint: 'Pending proposals left undecided this long move to Archive.', min: 1, max: 720 },
  { key: 'keyword_ttl_hours', label: 'Topic keyword TTL (hours)', hint: 'Counted from approval, renewal or restore (default 24h).', min: 1, max: 2160 },
  { key: 'keyword_archive_retention_days', label: 'Delete archived keywords after (days)', hint: '0 keeps archived keywords indefinitely.', min: 0, max: 365 },
  { key: 'proposal_archive_retention_days', label: 'Delete archived proposals after (days)', hint: '0 keeps expired proposals indefinitely.', min: 0, max: 365 },
  { key: 'renewal_min_natural_items', label: 'Min organic items for renewal', hint: 'Seed/RSS items required in a topic before re-proposing an expired keyword.', min: 0, max: 1000 },
  { key: 'keyword_after_topic_inactive_hours', label: 'Stop after topic inactive (hours)', hint: 'Early brake counted from when the topic left ACTIVE.', min: 0, max: 720 },
  { key: 'keyword_max_empty_crawls', label: 'Empty crawls in a row', hint: 'Early brake after consecutive crawls pulling nothing into the topic.', min: 1, max: 100 },
  { key: 'max_keywords_per_topic', label: 'Active keywords per topic', hint: 'Approving one more archives the oldest of that topic.', min: 1, max: 20 },
  { key: 'max_topic_keywords', label: 'Active topic keywords in total', hint: 'Approvals beyond this are refused.', min: 1, max: 1000 },
];

/**
 * Strip revision metadata from a stored policy and fill defaults for auto-approve sources when missing.
 *
 * @param policy Policy read from the server.
 * @returns The editable fields only.
 */
export function policyInput(policy: KeywordPolicy): KeywordPolicyInput {
  return {
    proposal_ttl_hours: policy.proposal_ttl_hours,
    expire_proposals_when_topic_inactive: policy.expire_proposals_when_topic_inactive,
    keyword_ttl_hours: policy.keyword_ttl_hours,
    user_keyword_default_ttl_hours: policy.user_keyword_default_ttl_hours ?? null,
    keyword_after_topic_inactive_hours: policy.keyword_after_topic_inactive_hours,
    keyword_max_empty_crawls: policy.keyword_max_empty_crawls,
    action: policy.action,
    keyword_archive_retention_days: policy.keyword_archive_retention_days,
    proposal_archive_retention_days: policy.proposal_archive_retention_days,
    renewal_min_natural_items: policy.renewal_min_natural_items,
    max_keywords_per_topic: policy.max_keywords_per_topic,
    max_topic_keywords: policy.max_topic_keywords,
    sweep_enabled: policy.sweep_enabled,
    auto_approve: policy.auto_approve ?? false,
    auto_approve_min_score: policy.auto_approve_min_score ?? 80,
    auto_approve_sources: policy.auto_approve_sources?.length ? [...policy.auto_approve_sources] : [...keywordSources],
  };
}

/**
 * Admin settings for keyword proposals: LLM auto-approve on top for quick access, followed by
 * expiry, archive and renewal policy (ADR-0033, ADR-0041). Both panels save together against the same revision.
 */
export function KeywordPolicyPanel() {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const query = useQuery({ queryKey: ['keyword-policy', mode], queryFn: ({ signal }) => proposalApi(mode).policy(signal) });
  const [draft, setDraft] = useState<KeywordPolicyInput | null>(null), [saved, setSaved] = useState(false);
  useEffect(() => { if (query.data) setDraft(policyInput(query.data)); }, [query.data]);
  const save = useMutation({
    mutationFn: () => proposalApi(mode).updatePolicy(draft!, query.data!.revision),
    onSuccess: () => { setSaved(true); void client.invalidateQueries({ queryKey: ['keyword-policy', mode] }); },
  });
  const set = (patch: Partial<KeywordPolicyInput>) => { setSaved(false); setDraft(current => current && { ...current, ...patch }); };
  const toggleAutoSource = (source: KeywordSource, checked: boolean) => {
    if (!draft) return;
    const next = checked
      ? keywordSources.filter(item => item === source || draft.auto_approve_sources.includes(item))
      : draft.auto_approve_sources.filter(item => item !== source);
    set({ auto_approve_sources: next });
  };
  const validSources = Boolean(draft && draft.auto_approve_sources.length > 0);
  return <QueryState query={query}>{draft && <form onSubmit={event => { event.preventDefault(); if (validSources) save.mutate(); }}>
    <Panel
      title="LLM auto-approve"
      description="When enabled, after each completed live processing run the server automatically approves PENDING live proposals recommended by the LLM (APPROVE) at or above the score threshold, reusing the caps and TTL below. Backtest proposals are never auto-approved, and each batch sends one grouped notification."
    >
      <label className="check-field"><input type="checkbox" checked={draft.auto_approve}
        onChange={event => set({ auto_approve: event.target.checked })}/><span>{t('Enable LLM auto-approve for live proposals')}</span></label>
      <div className="form-grid">
        <Field label="Auto-approve minimum LLM score" hint="Score 0-100 from Decisions review (default 80). Below this stays PENDING for human review.">
          <input type="number" min={0} max={100} required value={draft.auto_approve_min_score}
            onChange={event => set({ auto_approve_min_score: Number(event.target.value) })}/>
        </Field>
        <Field label="Default sources for auto-approve" hint="At least one scraper source must stay selected.">
          <fieldset className="source-choices" aria-label={t('Default sources for auto-approve')}>
            {keywordSources.map(source => (
              <label className="check-field" key={source}>
                <input type="checkbox" checked={draft.auto_approve_sources.includes(source)}
                  onChange={event => toggleAutoSource(source, event.target.checked)}/>
                <span>{sourceNames[source]}</span>
              </label>
            ))}
          </fieldset>
        </Field>
      </div>
      {!validSources && <Notice>{t('Choose at least one default source for auto-approve.')}</Notice>}
    </Panel>

    <Panel title="Expiry & archive policy" description="Pending proposals and topic keywords expire to Archive so old events stop flooding the lists or using crawl time. Archived items can be restored, or are permanently deleted after their retention window.">
      <div className="form-grid">
        {numberFields.map(field => <Field key={field.key} label={field.label} hint={field.hint}>
          <input type="number" min={field.min} max={field.max} required value={draft[field.key]}
            onChange={event => set({ [field.key]: Number(event.target.value) } as Partial<KeywordPolicyInput>)}/>
        </Field>)}
        <Field label="Default user keyword TTL (hours)" hint="Pre-filled when adding or restoring a USER keyword. Leave blank for no expiry.">
          <input type="number" min={1} max={8760} placeholder={t('No expiry')} value={draft.user_keyword_default_ttl_hours ?? ''}
            onChange={event => set({ user_keyword_default_ttl_hours: event.target.value === '' ? null : Number(event.target.value) })}/>
        </Field>
        <Field label="Action when a keyword expires" hint="Archive stops crawling and hides it in the Archive tab; Notify only flags it.">
          <select value={draft.action} onChange={event => set({ action: event.target.value as ExpiryAction })}>
            <option value="ARCHIVE">{t('Archive')}</option><option value="NOTIFY">{t('Notify')}</option>
          </select>
        </Field>
      </div>
      <label className="check-field"><input type="checkbox" checked={draft.expire_proposals_when_topic_inactive}
        onChange={event => set({ expire_proposals_when_topic_inactive: event.target.checked })}/><span>{t('Expire pending proposals when their topic is no longer active')}</span></label>
      <label className="check-field"><input type="checkbox" checked={draft.sweep_enabled}
        onChange={event => set({ sweep_enabled: event.target.checked })}/><span>{t('Run the expiry sweep')}</span></label>
    </Panel>

    <div className="save-bar" role="region" aria-label={t('Save policy bar')}>
      {saved && <Notice success>{t('Policy saved.')}</Notice>}
      <ErrorBox error={save.error}/>
      <div className="save-bar-main">
        <span className="save-bar-summary muted">{t('Applies to LLM auto-approve and the 15-minute expiry sweep.')}</span>
        <div className="save-bar-actions"><Button type="submit" busy={save.isPending} disabled={!validSources}><Save size={15}/>{t('Save policy')}</Button></div>
      </div>
    </div>
  </form>}</QueryState>;
}
