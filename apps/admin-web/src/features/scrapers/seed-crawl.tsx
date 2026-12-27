import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { PowerOff } from 'lucide-react';
import { usePreferences } from '../../app/context';
import type { Seed, SeedCrawlFilter, Source } from '../../data/contracts';
import { scraperApi } from '../../data/scraper-api';
import { Button, ErrorBox, Facts, Modal, Time } from '../../components/ui';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { explainCode } from '../runs/error-codes';
import { applyToEach, type BulkOutcome } from './bulk-actions';

/** Crawl filters of the seed table with their labels. */
export const crawlFilters: { value: SeedCrawlFilter; label: string }[] = [
  { value: 'FAILING', label: 'Last crawl failed' },
  { value: 'SILENT', label: 'No post seen yet' },
  { value: 'DORMANT', label: 'No post for a long time' },
];

/** What a filter means and what to check before turning its seeds off. */
export const crawlFilterHints: Record<SeedCrawlFilter, string> = {
  FAILING: 'Their latest crawl failed. A single failure can be temporary; several in a row usually mean a removed or renamed channel.',
  SILENT: 'Crawled without error but no recent post came back. After only one or two crawls this can be a loading problem, so open a few channels first.',
  DORMANT: 'No post for a long time since the queue started following them. They are already crawled at the slowest pace.',
};

/** Error text of queue-only codes; scraper codes are explained by `explainCode`. */
const errorTexts: Record<string, string> = {
  CONTENT_UNAVAILABLE: 'The page has no public content, or was removed or renamed.',
  OUTCOME_UNKNOWN: 'The scraper stopped before reporting this channel.',
};

/**
 * Crawl cells of one seed row: last crawl with its error, next crawl with its interval, posting rate.
 *
 * @param seed Seed with the crawl state joined by the server; missing before its first queue check.
 * @param queued Whether the queue crawls the source; otherwise a seed has no due time of its own.
 */
export function SeedCrawlCells({ seed, queued }: { seed: Seed; queued: boolean }) {
  const t = useT(), crawl = seed.crawl;
  const explained = crawl?.last_error ? errorTexts[crawl.last_error] ?? explainCode(crawl.last_error) : null;
  return <>
    <td className="muted">
      <Time value={crawl?.last_attempt_at} empty="Never"/>
      {crawl && crawl.consecutive_failures > 0 && <small className="block crawl-error" title={explained ? t(explained) : undefined}><Facts items={[t('{count} failures in a row', { count: crawl.consecutive_failures }), crawl.last_error && <code>{crawl.last_error}</code>]}/></small>}
    </td>
    {queued && <td className="muted nowrap">
      {!crawl || !seed.is_active ? '—' : Date.parse(crawl.next_due_at) <= Date.now() ? t('Due now') : <Time value={crawl.next_due_at}/>}
      {crawl && seed.is_active && crawl.interval_hours > 0 && <small className="block">{t('every {count} h', { count: crawl.interval_hours })}</small>}
    </td>}
    <td className="muted">
      {crawl?.posts_per_day == null ? '—' : number(crawl.posts_per_day)}
      {crawl?.last_success_at && <small className="block">{crawl.latest_published_at ? <>{t('latest')} <Time value={crawl.latest_published_at}/></> : t('no post seen yet')}</small>}
    </td>
  </>;
}

/** Read every active seed matching a crawl filter, page by page. */
async function matchingSeeds(mode: Parameters<typeof scraperApi>[0], source: Source, filter: SeedCrawlFilter): Promise<Seed[]> {
  const seeds: Seed[] = [];
  for (let page = 1; ; page++) {
    const result = await scraperApi(mode).seeds(source, { 'filter[is_active]': 'true', 'filter[crawl]': filter, 'page[number]': page, 'page[size]': 100, sort: 'display_name' });
    seeds.push(...result.items);
    if (page >= result.page.total_pages) return seeds;
  }
}

/**
 * Button that turns off every active seed matching the crawl filter, across pages, after showing them.
 *
 * @param source Scraper source.
 * @param filter Crawl filter in use.
 * @param onDone Receives the outcome once the seeds were changed.
 */
export function DisableMatching({ source, filter, onDone }: { source: Source; filter: SeedCrawlFilter; onDone: (outcome: BulkOutcome) => void }) {
  const t = useT(), { mode } = usePreferences();
  const [seeds, setSeeds] = useState<Seed[] | null>(null);
  const find = useMutation({ mutationFn: () => matchingSeeds(mode, source, filter), onSuccess: setSeeds });
  const disable = useMutation({
    mutationFn: (targets: Seed[]) => applyToEach(targets, seed => scraperApi(mode).saveSeed(source, { target_key: seed.target_key, display_name: seed.display_name, url: seed.url, channel_config: seed.channel_config, is_active: false }, seed.id)),
    onSuccess: outcome => { onDone(outcome); if (!outcome.failed) setSeeds(null); },
  });
  return <>
    <div className="crawl-filter-hint"><p className="muted text-sm">{t(crawlFilterHints[filter])}</p>
      <Button variant="secondary" busy={find.isPending} onClick={() => { disable.reset(); find.mutate(); }}><PowerOff size={14}/>{t('Disable all matching')}</Button></div>
    <ErrorBox error={find.error}/>
    <Modal open={seeds !== null} onOpenChange={open => { if (!open && !disable.isPending) setSeeds(null); }} title="Disable these seeds?"
      description="Disabled seeds are not crawled but stay in the list, so you can enable them again.">
      {seeds && <>
        {seeds.length ? <ul className="confirm-list">{seeds.map(seed => <li key={seed.id}>{seed.display_name || seed.target_key}</li>)}</ul> : <p className="muted">{t('No active seed matches this filter.')}</p>}
        <ErrorBox error={disable.error ?? disable.data?.error}/>
        <div className="form-actions">
          <Button variant="secondary" disabled={disable.isPending} onClick={() => setSeeds(null)}>{t('Cancel')}</Button>
          {seeds.length > 0 && <Button busy={disable.isPending} onClick={() => disable.mutate(seeds)}><PowerOff size={14}/>{t('Disable {count}', { count: seeds.length })}</Button>}
        </div>
      </>}
    </Modal>
  </>;
}
