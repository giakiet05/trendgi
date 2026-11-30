import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../app/context';
import { AppLayout } from '../app/layout';
import { AccessPage } from '../features/system/access';
import { PrivacyPage } from '../features/privacy/page';
import { allowed, pageAccess, signInHref, type Principal } from './auth-api';

/** Stub the backend with a principal (null = visitor) and record calls. */
function backend(principal: Principal | null, users: unknown[] = []) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const data = url.startsWith('/api/v1/auth/me') ? { principal }
      : url.startsWith('/api/v1/admin/system/info') ? { mode: 'production', version: 'v0.8.0' }
        : url.startsWith('/api/v1/admin/system/access') ? (init?.method === 'PUT' ? users[0] : users)
          : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  localStorage.setItem('thesis.dashboard.mode', 'hybrid');
});

describe('page access (plan v0.8 3.15)', () => {
  it('mirrors the server: trend pages public, the rest signed in, Access admin-only', () => {
    expect(pageAccess('/admin')).toBe('public');
    expect(pageAccess('/privacy')).toBe('public');
    expect(pageAccess('/admin/trends/t1')).toBe('public');
    expect(pageAccess('/admin/items')).toBe('viewer');
    expect(pageAccess('/admin/processing/configuration')).toBe('viewer');
    expect(pageAccess('/admin/system/access')).toBe('admin');
    const viewer: Principal = { email: 'v@example.org', role: 'VIEWER', kind: 'user' };
    expect(allowed('viewer', null)).toBe(false);
    expect(allowed('viewer', viewer)).toBe(true);
    expect(allowed('admin', viewer)).toBe(false);
    expect(signInHref('/admin/items?q=x')).toBe('/api/v1/auth/login?return_to=%2Fadmin%2Fitems%3Fq%3Dx');
  });

  it('shows the privacy policy to a visitor without signing in', async () => {
    backend(null);
    render(<AppProviders><MemoryRouter initialEntries={['/privacy']}><Routes><Route element={<AppLayout/>}><Route path="/privacy" element={<PrivacyPage/>}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByRole('heading', { name: 'Privacy policy' })).toBeInTheDocument();
    expect(screen.getByText(/drive\.file/)).toBeInTheDocument();
    expect(screen.queryByText('Sign in to open this page')).not.toBeInTheDocument();
  });

  it('asks a visitor to sign in instead of opening an operator page', async () => {
    backend(null);
    render(<AppProviders><MemoryRouter initialEntries={['/admin/processing']}><Routes><Route element={<AppLayout/>}><Route path="/admin/processing" element={<p>runs page</p>}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByText('Sign in to open this page')).toBeInTheDocument();
    expect(screen.queryByText('runs page')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Runs/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /Sign in/ }).length).toBeGreaterThan(0);
  });

  it('shows the signed-in email and opens operator pages', async () => {
    backend({ email: 'boss@example.org', role: 'ADMIN', kind: 'user' });
    render(<AppProviders><MemoryRouter initialEntries={['/admin/processing']}><Routes><Route element={<AppLayout/>}><Route path="/admin/processing" element={<p>runs page</p>}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByText('runs page')).toBeInTheDocument();
    expect(screen.getAllByText('boss@example.org').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: /Access/ }).length).toBeGreaterThan(0);
  });
});

describe('Access tab', () => {
  it('lists the bootstrap admin read-only and adds an email', async () => {
    const calls = backend({ email: 'boss@example.org', role: 'ADMIN', kind: 'user' }, [
      { email: 'boss@example.org', role: 'ADMIN', added_by: 'AUTH_BOOTSTRAP_ADMIN_EMAIL', created_at: '', updated_at: '', bootstrap: true },
    ]);
    render(<AppProviders><MemoryRouter><AccessPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText(/always admin/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Remove/ })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'not-an-email' } });
    fireEvent.click(screen.getByRole('button', { name: /Add/ }));
    expect(screen.getByText('Enter a plain email address.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'New@Example.org' } });
    fireEvent.click(screen.getByRole('button', { name: /Add/ }));
    await waitFor(() => {
      const put = calls.find(call => call.init?.method === 'PUT');
      expect(put?.url).toBe('/api/v1/admin/system/access/new%40example.org');
      expect(JSON.parse(String(put?.init?.body))).toEqual({ role: 'VIEWER' });
    });
  });
});
