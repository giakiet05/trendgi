import { Images, Info } from 'lucide-react';
import type { RuntimeValues, Source } from '../../data/contracts';
import { Field } from '../../components/ui';
import { collectionOptionFields } from '../../lib/validation';
import { useT } from '../../lib/i18n';

/** Show an observed optional-collection flag without inventing a scraper default. */
function flagLabel(value: number | boolean | undefined): string {
  return typeof value === 'boolean' ? value ? 'On' : 'Off' : 'Unavailable';
}

/**
 * Hint of an override field: only when an override is saved, as "Default X · saved Y".
 * Without a saved override the input's placeholder already shows the default, so no hint is rendered.
 * @param format Renders a value for display (numbers, On/Off, sentinels).
 */
export function overrideHint(saved: number | boolean | undefined, fallback: number | boolean | undefined, format: (value: number | boolean | undefined) => string): string | undefined {
  return saved === undefined ? undefined : `Default ${format(fallback)} · saved ${format(saved)}`;
}

/** Edit per-source image/transcript flags while preserving explicit false and inherited defaults. */
export function CollectionOptions({ source, values, defaults, saved, onChange }: {
  source: Source;
  values: Record<string, string>;
  defaults?: RuntimeValues;
  saved: RuntimeValues | null;
  onChange: (values: Record<string, string>) => void;
}) {
  const t = useT();
  const fields = collectionOptionFields[source];
  if (!fields.length) return <p className="body-copy muted">{t('News RSS currently collects text only.')}</p>;
  const explanation = t('Image links are kept when downloads are off. Video transcripts are collected only when available.');
  return <div className="field-group">
    <h3 className="section-label with-icon"><Images size={15}/>{t('Optional content')}<span className="info-tip" title={explanation} aria-label={explanation} role="img"><Info size={13}/></span></h3>
    <div className="form-grid">{fields.map(field => <Field key={field}
      label={field === 'download_images' ? 'Download images' : field === 'fetch_transcript' ? 'Fetch video transcripts' : 'Fetch top comments'}
      hint={overrideHint(saved?.[field], defaults?.[field], flagLabel)}>
      <select value={values[field] ?? ''} onChange={event => onChange({ ...values, [field]: event.target.value })}>
        <option value="">{`${t('Default')} (${t(flagLabel(defaults?.[field]))})`}</option><option value="true">{t('On')}</option><option value="false">{t('Off')}</option>
      </select>
    </Field>)}</div>
  </div>;
}
