import { Link } from 'react-router';
import { RotateCcw } from 'lucide-react';
import { reinstateTopicAction, useAnalyticsAction, useTopicChecks } from '../../data/analytics-api';
import type { Topic, TopicCheck } from '../../data/contracts';
import { usePreferences } from '../../app/context';
import { Badge, Button, Empty, ErrorBox, Facts, Panel, QueryState } from '../../components/ui';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Why a check was made. */
const signalText: Record<string, string> = { CLUSTER_DROPPED: 'Its main cluster was dropped', SCHEDULED: 'Regular check', PENDING: 'The previous check was not sure', NEW_TOPIC: 'New topic', RETURNED: 'It came back after being taken down', IDENTICAL_NAME: 'Both have the same name' };
/** What each LLM answer means; codes come from the review step's two questions. */
const answerText: Record<string, string> = {
  ON_MATTER: 'posts on topic',
  // Checks made before v0.9.24 asked one question about the whole sample.
  MORE_THAN_HALF: 'more than half on topic', THIRD_TO_HALF: 'a third to half on topic', UNDER_THIRD: 'under a third on topic',
  SAME: 'same story', PART: 'one is part of the other', FIRST_IN_SECOND: 'this topic is part of the other', SECOND_IN_FIRST: 'the other is part of this topic', DIFFERENT: 'different stories',
};

/** Whole percent of a 0-1 share. */
function percent(value: number): string { return `${Math.round(value * 100)}%`; }

/** The likeliest answer of a check with its probability, or null when the LLM gave none. @param check Check to read. */
export function likeliestAnswer(check: Pick<TopicCheck, 'probabilities'>): { answer: string; probability: number } | null {
  const best = Object.entries(check.probabilities ?? {}).sort((a, b) => b[1] - a[1])[0];
  return best ? { answer: best[0], probability: best[1] } : null;
}

/** Text of an answer, seen from the topic whose page shows it: the LLM read the surviving topic first. @param check Check. @param answer Answer code. */
function answerLabel(check: Pick<TopicCheck, 'survivor'>, answer: string): string {
  const swapped: Record<string, string> = { FIRST_IN_SECOND: 'SECOND_IN_FIRST', SECOND_IN_FIRST: 'FIRST_IN_SECOND' };
  const seen = check.survivor ? answer : swapped[answer] ?? answer;
  return answerText[seen] ?? answer;
}

/** Rows of the check history, newest first. */
export function CheckRows({ checks }: { checks: TopicCheck[] }) {
  const t = useT();
  if (!checks.length) return <Empty title="Not checked yet" description="A topic is checked in the run that creates it, then in every run that still has posts for it."/>;
  return <div className="table-wrap"><table><thead><tr><th>{t('Run at')}</th><th>{t('Check')}</th><th>{t('Result')}</th><th>{t('LLM answer')}</th><th>{t('Why')}</th></tr></thead><tbody>
    {checks.map(check => {
      const best = likeliestAnswer(check);
      const facts = [...check.signals.map(signal => t(signalText[signal] ?? signal)), check.outcome === 'HELD' && t('Not merged: an admin edited one of them'), ...(check.kind === 'MATTER' ? []
        : [check.similarity != null && t('{share} alike', { share: percent(check.similarity) }), check.shared != null && t('{share} of posts in common', { share: percent(check.shared) })]),
        check.sampled != null && check.posts != null && t('{sampled} of {posts} posts read', { sampled: number(check.sampled), posts: number(check.posts) })].filter(Boolean);
      return <tr key={check.id}>
        <td className="nowrap">{date(check.at)}</td>
        <td>{check.kind === 'MATTER' ? t('Still its own story?') : <>{t(check.kind === 'NAME' ? 'Same story by name as' : 'Same story as')} {check.other ? <Link to={`/admin/topics/${check.other.id}`}>{check.other.name}</Link> : '—'}</>}</td>
        <td><div className="badge-row"><Badge value={check.outcome}/>{check.undone_at && <small className="muted">{t('Undone {time}', { time: date(check.undone_at) })}</small>}</div></td>
        <td>{best ? `${t(answerLabel(check, best.answer))} (${percent(best.probability)})` : <span className="muted">—</span>}</td>
        <td className="muted">{facts.length ? <Facts items={facts}/> : '—'}</td>
      </tr>;
    })}
  </tbody></table></div>;
}

/** Panel with every check of a topic; live mode only, because demo data keeps no history. @param topicId Topic identifier. */
export function TopicChecks({ topicId }: { topicId: string }) {
  const { mode } = usePreferences(), query = useTopicChecks(topicId);
  if (mode !== 'hybrid') return null;
  return <Panel title="Topic checks" description="Each time the review step asked whether this topic still holds its story, or is the same story as another topic. Newest first.">
    <QueryState query={query}>{query.data && <CheckRows checks={query.data}/>}</QueryState>
  </Panel>;
}

/** Notice on a topic the review step took down or merged, with the button that brings it back. @param topic Topic shown. */
export function RemovedNotice({ topic }: { topic: Pick<Topic, 'id' | 'removed'> }) {
  const t = useT(), action = useAnalyticsAction(), removed = topic.removed;
  if (!removed) return null;
  return <Panel title={removed.reason === 'DUPLICATE' ? 'Merged into another topic' : 'Taken down'}>
    <p className="body-copy">{t(removed.reason === 'DUPLICATE' ? 'The review step found that this topic tells the same story as another one, or a part of it. Its posts, trends and developments moved there.' : 'The review step found that most posts of this topic were no longer about its story. It is off every list and gets no new posts.')} {t('At {time}.', { time: date(removed.at) })}</p>
    <div className="badge-row">
      {removed.into && <Link className="button secondary" to={`/admin/topics/${removed.into}`}>{t('Open the other topic')}</Link>}
      <Button variant="secondary" busy={action.isPending} title={t('Returns its posts and trends. The review step will leave it alone from then on.')} onClick={() => action.mutate(reinstateTopicAction(topic.id))}><RotateCcw size={13}/>{t('Bring back')}</Button>
    </div>
    <ErrorBox error={action.error}/>
  </Panel>;
}
