import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { usePreferences } from '../../app/context';
import { keywordSources, sourceNames, type DataMode, type Keyword } from '../../data/contracts';
import { scraperApi } from '../../data/scraper-api';
import { Badge, Empty, Panel, QueryState, Time } from '../../components/ui';
import { useT } from '../../lib/i18n';
import { stopReasonNames } from './keyword-lifecycle';

/**
 * Read every scraper keyword proposed from one topic across all keyword sources.
 *
 * @param mode Live or demo data.
 * @param topicId Topic whose TOPIC keywords to read.
 * @param signal Cancels the requests.
 * @returns Keywords of all sources, active first, then by query.
 */
export async function fetchTopicKeywords(mode: DataMode, topicId: string, signal?: AbortSignal): Promise<Keyword[]> {
  const pages = await Promise.all(keywordSources.map(source => scraperApi(mode).keywords(source, { 'filter[topic_id]': topicId, 'page[size]': 100, sort: 'query' }, signal)));
  return pages.flatMap(page => page.items).sort((a, b) => Number(b.is_active) - Number(a.is_active) || a.query.localeCompare(b.query) || a.source.localeCompare(b.source));
}

/** Query key of a topic's scraper keywords; scraper mutations invalidate the `topic-keywords` prefix. */
export const topicKeywordsKey = (mode: DataMode, topicId: string) => ['scraper', mode, 'topic-keywords', topicId] as const;

/** One active query of a topic with the sources searching it and when its current active period started. */
export interface ActiveTopicQuery { query: string; sources: Keyword['source'][]; since: string }

/**
 * Group a topic's active keywords by query, oldest first, which is the order the server replaces them in.
 *
 * @param keywords Keywords of one topic.
 * @returns Active queries with their sources.
 */
export function activeTopicQueries(keywords: Keyword[]): ActiveTopicQuery[] {
  const byQuery = new Map<string, ActiveTopicQuery>();
  for (const keyword of keywords.filter(entry => entry.is_active)) {
    const since = keyword.activated_at ?? keyword.created_at, current = byQuery.get(keyword.query);
    if (!current) byQuery.set(keyword.query, { query: keyword.query, sources: [keyword.source], since });
    else { current.sources.push(keyword.source); if (since < current.since) current.since = since; }
  }
  return [...byQuery.values()].sort((a, b) => a.since.localeCompare(b.since) || a.query.localeCompare(b.query));
}

/** Topic detail panel listing the scraper keywords approved from this topic and their state on each source. */
export function TopicScraperKeywords({ topicId }: { topicId: string }) {
  const t = useT(), { mode } = usePreferences();
  const query = useQuery({ queryKey: topicKeywordsKey(mode, topicId), queryFn: ({ signal }) => fetchTopicKeywords(mode, topicId, signal) });
  return <Panel title="Scraper keywords" description="Search queries approved from this topic and what each source does with them. Manage them on the scraper pages.">
    <QueryState query={query}>{query.data && (query.data.length ? <div className="table-wrap"><table className="keywords-table">
      <thead><tr><th>{t('Keyword')}</th><th>{t('Source')}</th><th>{t('Status')}</th><th>{t('Active since')}</th><th>{t('Posts into topic')}</th></tr></thead>
      <tbody>{query.data.map(keyword => <tr key={keyword.id}>
        <td><strong className="record-title">{keyword.query}</strong></td>
        <td><Link className="inline-link" to={`/admin/scrapers/${keyword.source}?section=keywords${keyword.archived_at ? '&archived=true' : ''}`}>{sourceNames[keyword.source]}</Link></td>
        <td>
          {keyword.archived_at ? <Badge value="ARCHIVED"/> : <Badge value={keyword.is_active ? 'READY' : 'INACTIVE'}>{t(keyword.is_active ? 'Active' : 'Inactive')}</Badge>}
          {!keyword.is_active && keyword.disabled_reason && <small className="block muted">{t(stopReasonNames[keyword.disabled_reason])}</small>}
        </td>
        <td className="muted nowrap">{keyword.is_active ? <Time value={keyword.activated_at ?? keyword.created_at}/> : '—'}</td>
        <td className="muted">{keyword.items_into_topic ?? 0}</td>
      </tr>)}</tbody>
    </table></div> : <Empty title="No scraper keywords" description="Approve a keyword proposal of this topic to search for it on the scrapers."/>)}</QueryState>
  </Panel>;
}
