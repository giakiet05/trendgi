import { ExternalLink } from 'lucide-react';
import { palette } from '../../components/charts';
import { Empty, Panel, SourceBadge, Stat } from '../../components/ui';
import { sources, sourceNames, type EngagementSummary, type Item, type Source, type TrendComment, type TrendScore } from '../../data/contracts';
import { compactNumber, date, number, safeLink } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { EvidenceCards } from './parts';

/**
 * Compact table cell showing total interactions (primary) and views (secondary) for a trend or topic row
 * (plan v0.9.8 3.2). News-only topics or unmeasured records render an em dash, never 0.
 *
 * @param engagement Precomputed engagement summary, or null/undefined when unavailable.
 */
export function EngagementCell({ engagement }: { engagement?: EngagementSummary | null }) {
  const t = useT();
  if (!engagement || engagement.posts_with_metrics === 0 || (engagement.interactions_total == null && engagement.views_total == null)) {
    const hint = engagement && engagement.posts_total > 0 && engagement.posts_with_metrics === 0
      ? t('No engagement metrics reported (e.g. News-only)')
      : t('Engagement not measured yet');
    return <span className="muted" title={hint}>—</span>;
  }
  const interactions = engagement.interactions_total;
  const views = engagement.views_total;
  const tooltip = [
    interactions != null ? `${t('Interactions')}: ${number(interactions)}` : null,
    views != null ? `${t('Views')}: ${number(views)}` : null,
    t('{measured} of {total} posts have metrics', { measured: number(engagement.posts_with_metrics), total: number(engagement.posts_total) }),
  ].filter(Boolean).join(' · ');
  return <div className="engagement-cell" title={tooltip}>
    <strong>{interactions != null ? compactNumber(interactions) : '—'}</strong>
    {views != null && <small className="muted">{compactNumber(views)} {t('views')}</small>}
  </div>;
}

/**
 * Detailed engagement panel for Trend and Topic detail pages (plan v0.9.8 3.2).
 * Always breaks numbers down by platform so TikTok view volume does not obscure other sources,
 * keeps News (and any platform without metrics) as an em dash rather than 0, and lists top posts by interactions.
 *
 * @param engagement Precomputed engagement summary for the topic or trend episode.
 * @param items Snapshot items used to resolve `engagement.top_item_ids`.
 * @param scope Whether the summary covers a topic's latest run or a trend episode.
 */
export function EngagementPanel({ engagement, items, scope }: {
  engagement?: EngagementSummary | null;
  items: Item[];
  scope: 'topic' | 'trend';
}) {
  const t = useT();
  const description = scope === 'trend'
    ? 'Observed interactions and views across posts in this episode, broken down by platform.'
    : 'Observed interactions and views across posts in this topic, broken down by platform.';
  if (!engagement) {
    return <Panel title="Engagement" description={description}>
      <Empty title="Not measured yet" description="Engagement totals appear after the next trend evaluation run."/>
    </Panel>;
  }
  const presentSources = sources.filter(source => Boolean(engagement.by_source[source]));
  const maxInteractions = Math.max(1, ...presentSources.map(source => engagement.by_source[source]?.interactions ?? 0));
  const maxViews = Math.max(1, ...presentSources.map(source => engagement.by_source[source]?.views ?? 0));
  const itemById = new Map(items.map(item => [item.id, item]));
  const topItems = engagement.top_item_ids.map(id => itemById.get(id)).filter((item): item is Item => Boolean(item));
  const newsOnly = engagement.posts_total > 0 && engagement.posts_with_metrics === 0;
  return <Panel title="Engagement" description={description}>
    <div className="stats-grid engagement-stats">
      <Stat
        label="Total interactions"
        value={engagement.interactions_total != null ? compactNumber(engagement.interactions_total) : '—'}
        note={engagement.interactions_total != null ? number(engagement.interactions_total) : undefined}
        detail={newsOnly ? 'No platform in this group reports engagement metrics' : 'Likes, comments, shares, reposts, quotes and saves (excludes views)'}
      />
      <Stat
        label="Total views"
        value={engagement.views_total != null ? compactNumber(engagement.views_total) : '—'}
        note={engagement.views_total != null ? number(engagement.views_total) : undefined}
        detail="Sum of observed views across platforms that report them"
      />
      <Stat
        label="Posts with metrics"
        value={`${number(engagement.posts_with_metrics)} / ${number(engagement.posts_total)}`}
        detail={engagement.posts_with_metrics < engagement.posts_total ? 'News articles do not report engagement metrics and are excluded from totals' : 'All posts reported engagement metrics'}
      />
    </div>
    {presentSources.length > 0 && <>
      <h3 className="subheading">{t('By platform')}</h3>
      <div className="table-wrap">
        <table className="engagement-platform-table">
          <thead>
            <tr>
              <th>{t('Platform')}</th>
              <th className="numeric">{t('Posts with metrics')}</th>
              <th className="numeric">{t('Interactions')}</th>
              <th className="numeric">{t('Views')}</th>
            </tr>
          </thead>
          <tbody>
            {presentSources.map((source: Source) => {
              const row = engagement.by_source[source]!;
              return <tr key={source}>
                <td><SourceBadge source={source}/></td>
                <td className="numeric muted">{number(row.posts_with_metrics)} / {number(row.posts)}</td>
                <td className="numeric">
                  {row.interactions != null ? <div className="engagement-bar-cell">
                    <strong title={number(row.interactions)}>{compactNumber(row.interactions)}</strong>
                    <div className="bar-track"><span style={{ background: palette[source], width: `${Math.max(2, (row.interactions / maxInteractions) * 100)}%` }}/></div>
                  </div> : <span className="muted" title={t('{source} does not report interactions', { source: sourceNames[source] })}>—</span>}
                </td>
                <td className="numeric">
                  {row.views != null ? <div className="engagement-bar-cell">
                    <span title={number(row.views)}>{compactNumber(row.views)}</span>
                    <div className="bar-track"><span style={{ background: palette[source], width: `${Math.max(2, (row.views / maxViews) * 100)}%` }}/></div>
                  </div> : <span className="muted" title={t('{source} does not report views', { source: sourceNames[source] })}>—</span>}
                </td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <div className="panel-note">{t('Raw totals are heavily dominated by TikTok views; compare platforms individually rather than by one combined total.')}</div>
    </>}
    {topItems.length > 0 && <>
      <h3 className="subheading">{t('Top posts by engagement')}</h3>
      <EvidenceCards items={topItems}/>
    </>}
  </Panel>;
}

interface ScoreRow {
  code: 'B' | 'V' | 'S' | 'C' | 'E';
  label: string;
  hint: string;
  value: number | null;
  weight: number | null;
}

/**
 * TrendScore decomposition panel showing all five components (B, V, S, C, E) alongside their configured weights
 * (plan v0.9.8 3.3). When Engagement (`E`) is null (e.g. News-only topics), it is explicitly labelled
 * "Not measurable" rather than 0.
 *
 * @param score Latest TrendScore record of the trend, or null when unavailable.
 * @param engagement Optional engagement summary to clarify when `E` is unmeasurable due to News-only posts.
 */
export function ScoreBreakdownPanel({ score, engagement }: {
  score?: TrendScore | null;
  engagement?: EngagementSummary | null;
}) {
  const t = useT();
  if (!score) {
    return <Panel title="TrendScore breakdown" description="Weighted components of the 0–100 TrendScore (B, V, S, C, E).">
      <Empty title="Not scored yet" description="TrendScore components appear after an evaluation run with score parameters enabled."/>
    </Panel>;
  }
  const weights = score.weights;
  const rows: ScoreRow[] = [
    { code: 'B', label: 'Burst', hint: 'Episode volume relative to baseline', value: score.burst, weight: weights?.burst ?? null },
    { code: 'V', label: 'Velocity', hint: 'Rise from the previous window to the busiest window', value: score.velocity, weight: weights?.velocity ?? null },
    { code: 'S', label: 'Spread', hint: 'Channel diversity and reach outside seed channels', value: score.spread, weight: weights?.spread ?? null },
    { code: 'C', label: 'Platform coverage', hint: 'Share of active platforms carrying the topic', value: score.coverage, weight: weights?.coverage ?? null },
    { code: 'E', label: 'Engagement', hint: 'Mean log interactions relative to each source median', value: score.engagement, weight: weights?.engagement ?? null },
  ];
  const newsOnly = Boolean(engagement && engagement.posts_total > 0 && engagement.posts_with_metrics === 0);
  const totalWeight = rows.reduce((sum, row) => sum + (row.value != null && row.weight != null ? row.weight : 0), 0);
  return <Panel
    title="TrendScore breakdown"
    description="Weighted components of the 0–100 TrendScore (B, V, S, C, E). Missing components are excluded and remaining weights are renormalized."
    action={<div className="score-total-badge"><span>{t('Trend score')}</span><strong>{score.score == null ? '—' : Math.round(score.score)}</strong></div>}
  >
    <ul className="score-breakdown">
      {rows.map(row => {
        const pct = row.value != null ? Math.round(row.value * 100) : null;
        const effectiveWeight = row.value != null && row.weight != null && totalWeight > 0 ? Math.round((row.weight / totalWeight) * 100) : null;
        return <li key={row.code}>
          <div className="score-breakdown-head">
            <span className="score-component-name">
              <code className="score-code">{row.code}</code>
              <strong>{t(row.label)}</strong>
              <small className="muted">{t(row.hint)}</small>
            </span>
            <span className="score-component-meta">
              {row.weight != null && <small className="muted" title={t('Configured weight')}>{t('weight')} {row.weight}{effectiveWeight != null ? ` (${effectiveWeight}%)` : ''}</small>}
              {pct != null
                ? <strong className="numeric">{pct}%</strong>
                : <span className="muted">{t(row.code === 'E' ? 'Not measurable' : 'Not available')}</span>}
            </span>
          </div>
          <div className="bar-track">
            <span style={{ width: pct != null ? `${Math.max(2, pct)}%` : '0%' }}/>
          </div>
          {row.code === 'E' && row.value == null && newsOnly && (
            <small className="muted">{t('News-only topics have no engagement metrics; E is excluded rather than counted as 0.')}</small>
          )}
        </li>;
      })}
    </ul>
  </Panel>;
}

/**
 * Anonymized top comments panel for Trend Detail (plan v0.9.8 3.9).
 * Shows comment text, platform badge, like count, timestamp, and a link to the original post without
 * displaying any commenter identity.
 *
 * @param comments Anonymized top comments attached to the trend.
 */
export function TopCommentsPanel({ comments }: { comments?: TrendComment[] }) {
  const t = useT();
  const list = comments ?? [];
  if (!list.length) return null;
  return <Panel
    title="Top comments"
    description="Representative public reactions sampled from this trend's posts. Commenter identities are anonymized."
  >
    <ul className="comment-list">
      {list.map(comment => {
        const link = safeLink(comment.url);
        return <li key={comment.id} className="comment-item">
          <div className="comment-meta">
            <SourceBadge source={comment.source}/>
            {comment.likes != null && <span className="muted numeric">{number(comment.likes)} {t('likes')}</span>}
            {comment.published_at && <span className="muted">{date(comment.published_at)}</span>}
            {link && <a className="evidence-link" href={link} target="_blank" rel="noreferrer">{t('Open original')} <ExternalLink size={12}/></a>}
          </div>
          <p className="comment-text">{comment.text}</p>
        </li>;
      })}
    </ul>
  </Panel>;
}
