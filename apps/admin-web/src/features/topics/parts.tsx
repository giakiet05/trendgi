import { Badge, Facts, Panel } from '../../components/ui';
import type { FacetsKind, Item, Topic } from '../../data/contracts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { EvidenceCards, itemsOf } from '../analytics/parts';

/** Why a topic has no parts, one line each. */
const noPartsReasons: Record<Exclude<FacetsKind, 'EVENT' | 'INCIDENT'>, string> = {
  NOT_ASKED: 'Not looked at for parts yet, usually because it has too few posts.',
  UNSETTLED: 'The LLM answers did not agree on how to divide this topic.',
  UNANSWERED: 'The LLM did not answer. The next run asks again.',
};

/**
 * Panel with the parts of a large topic, largest first, and the posts that fit none of them, or one line telling why it has none.
 * @param topic Topic with its parts; the panel is left out when it has none and the reason is unknown.
 * @param items Posts loaded with the topic.
 */
export function TopicPartsPanel({ topic, items }: { topic: Pick<Topic, 'facets' | 'facets_kind' | 'facets_other_size' | 'facets_off_topic_size'>; items: Item[] }) {
  const t = useT();
  const kind = topic.facets_kind;
  if (!topic.facets.length) {
    if (!kind || kind === 'EVENT') return null;
    return <Panel title="Topic parts"><p className="body-copy">{kind === 'INCIDENT' ? <><strong>{t('Incident')}</strong>{': '}{t('a single story, so it is not divided.')}</> : t(noPartsReasons[kind])}</p></Panel>;
  }
  const facets = [...topic.facets].sort((a, b) => b.size - a.size);
  return <Panel title="Topic parts" description="Parts of this large event. The LLM names and describes each part once, and the names stay." action={<Badge value="NEUTRAL">{t('Event')}</Badge>}>
    <ul className="topic-parts">{facets.map(facet => {
      const share = Math.round(facet.share * 100), posts = itemsOf(items, facet.representative_ids);
      return <li key={facet.id}>
        <div className="flex-between"><h3>{facet.name}</h3><Facts items={[t('{count} posts', { count: number(facet.size) }), <strong>{share}%</strong>]}/></div>
        <p className="muted body-copy">{facet.description}</p>
        <div className="bar-track" role="img" aria-label={`${facet.name} ${share}%`}><span style={{ width: `${share}%` }}/></div>
        {facet.summary ? <p className="topic-summary">{facet.summary}</p> : <p className="muted body-copy">{t('Too few posts for a summary. Readers do not see this part yet.')}</p>}
        <Facts items={[<><strong>{number(facet.new_24h)}</strong> {t('posts in 24 hours')}</>, facet.last_seen_at && <>{t('Newest post')} <strong>{date(facet.last_seen_at)}</strong></>]}/>
        {posts.length > 0 && <details className="tech-details"><summary>{t('Representative posts ({count})', { count: posts.length })}</summary><EvidenceCards items={posts}/></details>}
      </li>;
    })}</ul>
    <div className="topic-parts-outside">
      <div><strong>{t('{count} posts', { count: number(topic.facets_other_size) })}</strong><span>{t('On topic but in no part')}</span></div>
      <div><strong>{t('{count} posts', { count: number(topic.facets_off_topic_size) })}</strong><span>{t('Off topic')}</span></div>
    </div>
  </Panel>;
}
