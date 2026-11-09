import type { RuntimeValues, Source } from '../../data/contracts';
import { Field } from '../../components/ui';
import { collectionOptionFields } from '../../lib/validation';

/** Show an observed optional-collection flag without inventing a scraper default. */
function flagLabel(value: number | boolean | undefined): string {
  return typeof value === 'boolean' ? value ? 'On' : 'Off' : 'Unavailable';
}

/** Edit per-source image/transcript flags while preserving explicit false and inherited defaults. */
export function CollectionOptions({ source, values, defaults, saved, onChange }: {
  source: Source;
  values: Record<string, string>;
  defaults?: RuntimeValues;
  saved: RuntimeValues | null;
  onChange: (values: Record<string, string>) => void;
}) {
  const fields = collectionOptionFields[source];
  if (!fields.length) return <p className="body-copy muted">News RSS currently collects text only.</p>;
  return <>
    <h3 className="section-label">Optional content</h3>
    <p className="body-copy muted">Image links are kept when downloads are off. Video transcripts are collected only when available.</p>
    <div className="form-grid">{fields.map(field => <Field key={field}
      label={field === 'download_images' ? 'Download images' : 'Fetch video transcripts'}
      hint={`Scraper default: ${flagLabel(defaults?.[field])} · Saved effective: ${flagLabel(saved?.[field] ?? defaults?.[field])}`}>
      <select value={values[field] ?? ''} onChange={event => onChange({ ...values, [field]: event.target.value })}>
        <option value="">Inherit default</option><option value="true">On</option><option value="false">Off</option>
      </select>
    </Field>)}</div>
    <div className="divider"/>
  </>;
}
