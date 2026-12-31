import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { NotificationsPage, parseRecipientList } from './notifications';
import type { NotificationSendReport, NotificationSettings } from '../../data/notify-api';

const mockSettings: NotificationSettings = {
  email_configured: true,
  telegram_configured: false,
  email_enabled: true,
  email_recipients: ['ops@example.com'],
  telegram_enabled: false,
  telegram_chat_ids: [],
  on_auto_approve: true,
  on_alerts: true,
  on_new_trend: false,
  on_run_summary: true,
  on_high_memory: true,
  digest: {
    enabled: true,
    anchor_time: '08:00',
    interval_minutes: 1440,
    timezone: 'Asia/Ho_Chi_Minh',
    next_run_at: '2026-12-04T01:00:00Z',
  },
  last_digest_slot: null,
  last_sent_at: '2026-12-03T01:00:00Z',
  last_error: null,
  last_error_at: null,
  revision: 2,
  updated_at: '2026-12-03T01:00:00Z',
};

const apiMock = {
  settings: vi.fn<() => Promise<NotificationSettings>>(),
  updateSettings: vi.fn<(rev: number, input: unknown) => Promise<NotificationSettings>>(),
  sendTest: vi.fn<() => Promise<NotificationSendReport>>(),
  sendDigest: vi.fn<() => Promise<NotificationSendReport>>(),
};

let mockIsAdmin = true;

vi.mock('../../data/notify-api', () => ({
  notifyApi: () => apiMock,
}));

vi.mock('../../app/context', () => ({
  usePreferences: () => ({ mode: 'hybrid', setMode: vi.fn(), theme: 'light', setTheme: vi.fn(), storageError: null }),
}));

vi.mock('../../data/auth-api', () => ({
  useAuth: () => ({
    principal: { email: 'admin@example.com', role: mockIsAdmin ? 'ADMIN' : 'VIEWER', kind: 'user' },
    isAdmin: mockIsAdmin,
    signOut: vi.fn(),
  }),
}));

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <NotificationsPage/>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('NotificationsPage', () => {
  beforeEach(() => {
    mockIsAdmin = true;
    apiMock.settings.mockReset().mockResolvedValue(mockSettings);
    apiMock.updateSettings.mockReset().mockResolvedValue({ ...mockSettings, revision: 3 });
    apiMock.sendTest.mockReset().mockResolvedValue({
      sent_at: '2026-12-03T02:00:00Z',
      results: [
        { channel: 'email', status: 'sent', recipients: 1 },
        { channel: 'telegram', status: 'skipped', recipients: 0, error: 'channel disabled' },
      ],
    });
    apiMock.sendDigest.mockReset().mockResolvedValue({
      sent_at: '2026-12-03T02:01:00Z',
      results: [
        { channel: 'email', status: 'sent', recipients: 1 },
      ],
    });
  });

  it('parses newline and comma separated recipients cleanly', () => {
    expect(parseRecipientList(' a@b.com, c@d.com \n\n e@f.com ')).toEqual(['a@b.com', 'c@d.com', 'e@f.com']);
  });

  it('renders channel readiness, saves updated recipients and triggers send test', async () => {
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('Configured')).toBeInTheDocument();
    expect(screen.getByText('Not configured')).toBeInTheDocument();
    expect(screen.getByText('TELEGRAM_BOT_TOKEN')).toBeInTheDocument();

    const emailBox = screen.getByLabelText('Email recipients');
    await user.clear(emailBox);
    await user.type(emailBox, 'a@example.com, b@example.com');
    await user.click(screen.getByRole('button', { name: /Save settings/i }));

    await waitFor(() => expect(apiMock.updateSettings).toHaveBeenCalledTimes(1));
    expect(apiMock.updateSettings).toHaveBeenCalledWith(2, expect.objectContaining({
      email_recipients: ['a@example.com', 'b@example.com'],
      email_enabled: true,
    }));

    await user.click(screen.getByRole('button', { name: /Send test/i }));
    expect(await screen.findByLabelText('Test notification results')).toHaveTextContent('sent');
    expect(screen.getByLabelText('Test notification results')).toHaveTextContent('channel disabled');
  });

  it('shows read-only view for viewers', async () => {
    mockIsAdmin = false;
    renderPage();

    expect(await screen.findByText(/Read-only: only an ADMIN/i)).toBeInTheDocument();
    expect(await screen.findByLabelText('Email recipients')).toBeDisabled();
    expect(screen.queryByRole('button', { name: /Send test/i })).not.toBeInTheDocument();
  });
});
