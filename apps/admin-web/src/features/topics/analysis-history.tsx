import { useTopicAnalyses } from '../../data/analytics-api';
import type { TopicAnalysisRecord } from '../../data/contracts';
import { Badge, Empty, Panel, QueryState } from '../../components/ui';
import { usePreferences } from '../../app/context';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Readable reason a topic was analyzed again. */
const reasonText: Record<string, string> = { new: 'First analysis', 'members changed': 'Posts changed', requested: 'Requested by a user' };

/** Rows of the history table, newest first. */
export function HistoryRows({ analyses }: { analyses: TopicAnalysisRecord[] }) {
  const t = useT();
  if (!analyses.length) return <Empty title="No analysis history" description="Every LLM analysis of this topic is recorded here."/>;
  return <div className="table-wrap"><table><thead><tr><th>{t('Run at')}</th><th>{t('Latest development')}</th><th>{t('Sentiment')}</th><th>{t('Risk level')}</th><th className="numeric">{t('Posts')}</th><th>{t('Why')}</th></tr></thead><tbody>
    {[...analyses].sort((a, b) => b.evaluated_at.localeCompare(a.evaluated_at)).map(analysis => <tr key={analysis.run_id}>
      <td className="nowrap">{date(analysis.evaluated_at)}</td>
      <td>{analysis.development || analysis.summary || <span className="muted">—</span>}</td>
      <td>{analysis.sentiment ? <Badge value={analysis.sentiment}/> : '—'}</td>
      <td>{analysis.risk ? <Badge value={analysis.risk}/> : '—'}</td>
      <td className="numeric">{number(analysis.member_count)}</td>
      <td className="muted">{t(reasonText[analysis.reason] ?? analysis.reason)}</td>
    </tr>)}
  </tbody></table></div>;
}

/** Panel with every LLM analysis of a topic; live mode only, because demo data keeps no history. @param topicId Topic identifier. */
export function AnalysisHistory({ topicId }: { topicId: string }) {
  const { mode } = usePreferences(), query = useTopicAnalyses(topicId);
  if (mode !== 'hybrid') return null;
  return <Panel title="Analysis history" description="Each LLM analysis of this topic, newest first. The name and identity are written once and never change.">
    <QueryState query={query}>{query.data && <HistoryRows analyses={query.data}/>}</QueryState>
  </Panel>;
}
