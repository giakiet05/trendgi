import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { ApiError } from '../../data/client';
import type { QueueSettings } from '../../data/contracts';
import { resetDemo } from '../../data/demo-store';
import { scraperApi } from '../../data/scraper-api';
import { QueueSettingsForm } from './queue-settings-form';

/** Facebook settings with a changed error rest and a setting this page has no text for. */
const settings = (patch: Partial<QueueSettings> = {}): QueueSettings => ({ source: 'facebook', revision: 3, updated_at: '2026-12-27T03:00:00Z', settings: [
  { key: 'targets_per_day', group: 'BATCH', unit: 'COUNT', min: 0, max: 20000, default: 600, value: 600 },
  { key: 'error_pause_minutes', group: 'FAILURES', unit: 'MINUTES', min: 1, max: 10080, default: 5, value: 8 },
  { key: 'something_new', group: 'BATCH', unit: 'NUMBER', min: 0, max: 1, default: 0.5, value: 0.5 },
], ...patch });

/** Mount the form over the given server answer. */
async function mountForm(answer = settings()) {
  const api = scraperApi('demo');
  const load = vi.spyOn(api, 'queueSettings').mockResolvedValue(answer);
  render(<AppProviders><MemoryRouter><QueueSettingsForm source="facebook"/></MemoryRouter></AppProviders>);
  await screen.findByLabelText('Targets per day');
  return { api, load, form: within(screen.getByRole('form', { name: 'Queue settings' })), user: userEvent.setup() };
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });
afterEach(() => vi.restoreAllMocks());

describe('queue settings form', () => {
  it('shows every setting, with defaults as placeholders and changes as values', async () => {
    const { form } = await mountForm();
    expect(form.getByLabelText('Targets per day')).toHaveValue(null);
    expect(form.getByLabelText('Targets per day')).toHaveAttribute('placeholder', '600');
    expect(form.getByLabelText('First rest after a failed batch (minutes)')).toHaveValue(8);
    expect(form.getByLabelText('something_new')).toBeInTheDocument();
    expect(form.getByText('(1 changed)')).toBeInTheDocument();
    expect(form.getByRole('button', { name: 'Save queue settings' })).toBeDisabled();
  });

  it('saves an edit together with the numbers changed before', async () => {
    const { api, form, user } = await mountForm();
    const save = vi.spyOn(api, 'saveQueueSettings').mockResolvedValue(settings({ revision: 4 }));
    await user.type(form.getByLabelText('Targets per day'), '900');
    await user.click(form.getByRole('button', { name: 'Save queue settings' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith('facebook', 3, { targets_per_day: 900, error_pause_minutes: 8 }));
    expect(await form.findByText('Saved. The queue uses the new numbers within a minute.')).toBeInTheDocument();
  });

  it('returns to the defaults by sending nothing', async () => {
    const { api, form, user } = await mountForm();
    const save = vi.spyOn(api, 'saveQueueSettings').mockResolvedValue(settings({ revision: 4 }));
    await user.click(form.getByRole('button', { name: 'Use all defaults' }));
    await user.click(form.getByRole('button', { name: 'Save queue settings' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith('facebook', 3, {}));
  });

  it('names the fields of a refused value', async () => {
    const { api, form, user } = await mountForm();
    vi.spyOn(api, 'saveQueueSettings').mockRejectedValue(new ApiError('VALIDATION_FAILED', 'The request contains invalid values.', [{ field: 'values.error_pause_minutes', message: 'must not exceed max_pause_minutes' }]));
    await user.type(form.getByLabelText('Targets per day'), '900');
    await user.click(form.getByRole('button', { name: 'Save queue settings' }));
    expect(await form.findByText('“First rest after a failed batch” must not be larger than “Longest rest”.')).toBeInTheDocument();
    expect(form.getByLabelText('Targets per day')).toHaveValue(900);
  });

  it('keeps the edit after a conflict and saves it on the newer revision', async () => {
    const { api, load, form, user } = await mountForm();
    const save = vi.spyOn(api, 'saveQueueSettings').mockRejectedValueOnce(new ApiError('CONFIG_REVISION_CONFLICT', 'The configuration changed.')).mockResolvedValue(settings({ revision: 8 }));
    await user.type(form.getByLabelText('Targets per day'), '900');
    load.mockResolvedValue(settings({ revision: 7, settings: settings().settings.map(item => item.key === 'error_pause_minutes' ? { ...item, value: 10 } : item) }));
    await user.click(form.getByRole('button', { name: 'Save queue settings' }));
    await waitFor(() => expect(form.getByLabelText('First rest after a failed batch (minutes)')).toHaveValue(10));
    expect(form.getByLabelText('Targets per day')).toHaveValue(900);
    await user.click(form.getByRole('button', { name: 'Save queue settings' }));
    await waitFor(() => expect(save).toHaveBeenLastCalledWith('facebook', 7, { targets_per_day: 900, error_pause_minutes: 10 }));
  });
});
