import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider, useQueryClient } from '@tanstack/react-query';
import type { DataMode } from '../data/contracts';
import { advanceDemo, demoSnapshot, subscribeDemo } from '../data/demo-store';
import { ApiError } from '../data/client';

declare global { interface Window { __DASHBOARD_CONFIG__?: { dataMode?: DataMode; version?: string; publicSiteUrl?: string } } }
type Preferences = { mode: DataMode; setMode: (value: DataMode) => void; theme: 'light' | 'dark'; setTheme: (value: 'light' | 'dark') => void; storageError: string | null };
const PreferencesContext = createContext<Preferences | null>(null);
export const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 15000, retry: (count, error) => count < 1 && (!(error instanceof ApiError) || error.status >= 500 || error.code === 'NETWORK_ERROR' || error.code === 'REQUEST_TIMEOUT'), refetchOnWindowFocus: false }, mutations: { retry: false } } });

/** Restore public display preferences; never read or store service credentials. */
function preference(key: string): string | null { try { return localStorage.getItem(`thesis.dashboard.${key}`); } catch { return null; } }

/** Bind explicit data mode, browser theme, and the visible-only demo clock. */
function PreferenceProvider({ children }: { children: ReactNode }) {
  const [mode, updateMode] = useState<DataMode>(() => preference('mode') === 'demo' ? 'demo' : preference('mode') === 'hybrid' ? 'hybrid' : window.__DASHBOARD_CONFIG__?.dataMode === 'demo' ? 'demo' : 'hybrid');
  const [theme, updateTheme] = useState<'light' | 'dark'>(() => preference('theme') === 'dark' ? 'dark' : 'light');
  const [storageError, setStorageError] = useState<string | null>(null);
  const client = useQueryClient();
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const notify = subscribeDemo(() => { void client.invalidateQueries({ queryKey: ['scraper', 'demo'] }); void client.invalidateQueries({ queryKey: ['pipeline', 'demo'] }); });
    const timer = window.setInterval(() => { if (!document.hidden) advanceDemo(); }, 1000);
    return () => { notify(); window.clearInterval(timer); };
  }, [client]);
  /** Store preferences safely and retain an actionable warning on storage denial. */
  function persist(key: string, value: string) { try { localStorage.setItem(`thesis.dashboard.${key}`, value); } catch { setStorageError('Could not save preferences. Changes still apply for this session.'); } }
  return <PreferencesContext.Provider value={{ mode, setMode: value => { updateMode(value); persist('mode', value); }, theme, setTheme: value => { updateTheme(value); persist('theme', value); }, storageError }}>{children}</PreferencesContext.Provider>;
}

/** Mount application-wide data caching and public preferences. */
export function AppProviders({ children }: { children: ReactNode }) { return <QueryClientProvider client={queryClient}><PreferenceProvider>{children}</PreferenceProvider></QueryClientProvider>; }

/** Require provider wiring rather than silently returning default preferences. */
export function usePreferences(): Preferences { const value = useContext(PreferencesContext); if (!value) throw new Error('AppProviders is required'); return value; }

/** Subscribe analytical views to the isolated synthetic data store. */
export function useDemo() { return useSyncExternalStore(subscribeDemo, demoSnapshot, demoSnapshot); }
