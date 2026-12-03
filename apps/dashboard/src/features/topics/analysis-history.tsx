import { useTopicAnalyses } from '../../data/analytics-api';
import type { TopicAnalysisRecord } from '../../data/contracts';
import { Badge, Empty, Panel, QueryState } from '../../components/ui';
import { usePreferences } from '../../app/context';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Readable reason a topic was analyzed again. */
const reasonText: Record<string, string> = { new: 'New topic', 'members changed': 'Posts changed', requested: 'Requested by a user' };

/**
 * Indexes of analyses whose scope differs from the previous one, so drift stands out.
 *
 * @param analyses History oldest first.
 * @returns Set of row indexes where the scope changed.
 */
export function scopeChanges(analyses: TopicAnalysisRecord[]): Set<number> {
  const changed = new Set<number>();
  analyses.forEach((analysis, index) => { if (index > 0 && analysis.scope !== analyses[index - 1].scope) changed.add(index); });
  return changed;
}

/** Rows of the history table, oldest first; a scope change is marked on the row where it happened. */
function HistoryRows({ analyses }: { analyses: TopicAnalysisRecord[] }) {
  const t = useT();
  if (!analyses.length) return <Empty title="No analysis history" description="Analyses are recorded from v0.7 on; topics analyzed earlier only show their latest analysis."/>;
  const changed = scopeChanges(analyses);
  return <div className="table-wrap"><table><thead><tr><th>{t('Evaluated')}</th><th>{t('Name')}</th><th>{t('Scope')}</th><th>{t('Coherence')}</th><th>{t('Posts')}</th><th>{t('Why')}</th></tr></thead><tbody>
    {analyses.map((analysis, index) => <tr key={analysis.run_id} className={changed.has(index) ? 'scope-changed' : undefined}>
      <td className="nowrap">{date(analysis.evaluated_at)}</td>
      <td>{analysis.name ?? <span className="muted">—</span>}</td>
      <td className="nowrap"><Badge value={analysis.scope ?? undefined}/>{changed.has(index) && <small className="muted"> {t('changed')}</small>}</td>
      <td><Badge value={analysis.coherence ?? undefined}/></td>
      <td>{number(analysis.member_count)}</td>
      <td className="muted">{t(reasonText[analysis.reason] ?? analysis.reason)}</td>
    </tr>)}
  </tbody></table></div>;
}

/**
 * Panel with every LLM analysis of a topic (plan v0.7 T4): shows how its name and scope moved while its
 * posts changed. Live mode only, because demo data keeps no history.
 *
 * @param topicId Topic identifier.
 */
export function AnalysisHistory({ topicId }: { topicId: string }) {
  const { mode } = usePreferences(), query = useTopicAnalyses(topicId);
  if (mode !== 'hybrid') return null;
  return <Panel title="Analysis history" description="Each LLM analysis of this topic, oldest first. A topic is analyzed again when its posts change a lot, so its name and scope can drift.">
    <QueryState query={query}>{query.data && <HistoryRows analyses={query.data}/>}</QueryState>
  </Panel>;
}
