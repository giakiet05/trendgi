import { useState } from 'react';
import { Pencil } from 'lucide-react';
import { useUpdateTopicDomain } from '../../data/analytics-api';
import type { Topic, TopicDomain } from '../../data/contracts';
import { topicDomain, topicName } from '../../data/topics';
import { Badge, Button, ErrorBox, Modal } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Filter value of topics without a domain yet: the LLM is off, or has not written them. */
export const UNCLASSIFIED_DOMAIN = 'UNCLASSIFIED';

/**
 * The eight domains of plan v0.9.1 section 3.13 (chosen 06/12/2026) with the scope each one covers.
 * Labels are English UI strings; the Vietnamese dictionary maps them to the names Kiet chose.
 */
export const topicDomains: readonly { value: TopicDomain; label: string; hint: string }[] = [
  { value: 'NEWS', label: 'Current affairs', hint: 'Accidents, disasters, crimes, policy and law, education, environment, politics and foreign news. Wins when authorities act, even on a celebrity.' },
  { value: 'DRAMA', label: 'Drama', hint: 'Controversies, scandals, conflicts and private life of public figures. Always reviewed before the public site shows it.' },
  { value: 'ECONOMY', label: 'Economy & finance', hint: 'Prices, gold, stocks, banks, real estate, crypto.' },
  { value: 'TECH', label: 'Technology', hint: 'Products, AI, apps, digital platforms.' },
  { value: 'ENTERTAINMENT', label: 'Entertainment', hint: 'Works and professional activity: music videos, films, concerts, game shows, online trends.' },
  { value: 'SPORTS', label: 'Sports', hint: 'Matches, tournaments, transfers, results.' },
  { value: 'LIFESTYLE', label: 'Life & health', hint: 'Health care, food, travel, shopping, lifestyle.' },
  { value: 'OTHER', label: 'Other', hint: 'Scattered topics that fit no domain.' },
];

/**
 * English UI label of a domain code.
 * @param domain Domain code, or null/undefined.
 * @returns The label, `Unclassified` for a missing domain, or the raw code when unknown.
 */
export function domainLabel(domain: string | null | undefined): string {
  if (!domain) return 'Unclassified';
  return topicDomains.find(entry => entry.value === domain)?.label ?? domain;
}

/** Neutral badge naming a domain; "Unclassified" when missing. @param domain Effective domain code. */
export function DomainBadge({ domain }: { domain: string | null | undefined }) {
  const t = useT();
  return <Badge value={domain ? 'DOMAIN' : 'UNKNOWN'}>{t(domainLabel(domain))}</Badge>;
}

/**
 * Dialog choosing a topic's domain by hand, with a reset to the LLM answer when overridden.
 * @param topic Topic being edited.
 * @param onClose Called after saving, resetting or dismissing.
 */
export function DomainModal({ topic, onClose }: { topic: Topic; onClose: () => void }) {
  const t = useT(), update = useUpdateTopicDomain();
  const current = topicDomain(topic), llm = topic.domain;
  const [selected, setSelected] = useState<TopicDomain>(current ?? llm ?? 'NEWS');
  const save = (domain: TopicDomain | null) => update.mutate({ topicId: topic.id, domain }, { onSuccess: onClose });
  return <Modal open onOpenChange={open => { if (!open) onClose(); }} title="Change domain"
    description={`${topicName(topic)} · ${llm ? t('LLM chose {domain}', { domain: t(domainLabel(llm)) }) : t('No LLM domain yet')}`}>
    <div className="category-options" role="radiogroup" aria-label={t('Choose topic domain')}>
      {topicDomains.map(choice => (
        <label key={choice.value} className={`category-option ${selected === choice.value ? 'selected' : ''}`}>
          <input type="radio" name="topic-domain" value={choice.value} checked={selected === choice.value} onChange={() => setSelected(choice.value)}/>
          <div><strong>{t(choice.label)}</strong><p>{t(choice.hint)}</p></div>
        </label>
      ))}
    </div>
    {update.error && <ErrorBox error={update.error}/>}
    <div className="modal-footer-split">
      <div>{topic.domain_override && <Button variant="ghost" busy={update.isPending} onClick={() => save(null)}>{t('Reset to LLM')}</Button>}</div>
      <div className="form-actions">
        <Button variant="secondary" disabled={update.isPending} onClick={onClose}>{t('Cancel')}</Button>
        <Button variant="primary" disabled={selected === current && Boolean(topic.domain_override)} busy={update.isPending} onClick={() => save(selected)}>{t('Save domain')}</Button>
      </div>
    </div>
  </Modal>;
}

/**
 * Domain row of the topic detail page: effective domain, edit button and where it came from. The LLM chooses the
 * domain once, together with the name; only a user changes it afterwards.
 * @param topic Topic shown on the page.
 */
export function DomainReview({ topic }: { topic: Topic }) {
  const t = useT(), [editing, setEditing] = useState(false);
  return <div className="detail-pair">
    <span>{t('Domain')}</span>
    <div className="category-review">
      <DomainBadge domain={topicDomain(topic)}/>
      <Button variant="ghost" className="review-btn" onClick={() => setEditing(true)} title={t('Change the domain of this topic')}><Pencil size={13}/>{t('Change domain')}</Button>
      {topic.domain_override && <span className="reviewed-tag">{t('Edited')}</span>}
      <small className="muted">{topic.domain_override ? t('Human override · LLM: {domain}', { domain: t(domainLabel(topic.domain)) }) : t(topic.domain ? 'Classified by LLM' : 'Not classified yet')}</small>
    </div>
    {editing && <DomainModal topic={topic} onClose={() => setEditing(false)}/>}
  </div>;
}
