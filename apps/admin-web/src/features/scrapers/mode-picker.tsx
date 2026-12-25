import { CalendarClock, ListOrdered } from 'lucide-react';
import type { ScheduleMode } from '../../data/contracts';
import { Panel } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** The two ways a source is crawled automatically, in display order. */
const modes = [
  { mode: 'QUEUE', icon: <ListOrdered size={16}/>, label: 'Continuous crawling', text: 'Small batches all day; each seed and keyword has its own due time. Best for long lists.' },
  { mode: 'SCHEDULE', icon: <CalendarClock size={16}/>, label: 'Fixed times', text: 'Every active target in one run at set times. Best for short lists or data needed by a certain hour.' },
] as const;

/**
 * Choice of what starts the automatic runs of a source; it saves on click. A source uses one mode at a
 * time, so the queue and the schedule never crawl the same target twice. The caller turns automatic
 * crawling off with the change, so nothing starts in the new mode before an admin has checked it.
 *
 * @param mode Mode in use.
 * @param busy A save is in flight; the choice is disabled.
 * @param onChange Saves the chosen mode.
 */
export function ModePicker({ mode, busy, onChange }: { mode: ScheduleMode; busy: boolean; onChange: (mode: ScheduleMode) => void }) {
  const t = useT();
  return <Panel title="Crawl mode" description="Switching turns automatic crawling off until you turn it on again. A run in progress keeps going, and every target keeps its history and due time.">
    <div className="mode-choices" role="radiogroup" aria-label={t('Crawl mode')}>
      {modes.map(option => <label key={option.mode} className={`mode-choice ${mode === option.mode ? 'selected' : ''}`}>
        <input type="radio" name="crawl-mode" aria-label={t(option.label)} checked={mode === option.mode} disabled={busy} onChange={() => onChange(option.mode)}/>
        <span><strong>{option.icon}{t(option.label)}</strong><small>{t(option.text)}</small></span>
      </label>)}
    </div>
  </Panel>;
}
