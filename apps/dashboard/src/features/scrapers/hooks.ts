import { useQuery } from '@tanstack/react-query';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { useVisible } from '../../lib/hooks';

/** Cache source summaries by provider and stop polling when the page is hidden. */
export function useSummaries() {
  const { mode } = usePreferences(), visible = useVisible();
  return useQuery({ queryKey: ['scraper', mode, 'summaries'], queryFn: ({ signal }) => scraperApi(mode).summaries(signal), refetchInterval: visible ? 10000 : false });
}
