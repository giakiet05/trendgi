import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useSearchParams } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, ChartNoAxesCombined, ChartPie, ChevronRight, Database, DatabaseBackup, FileText, FlaskConical, FlaskRound, Globe, History, Inbox, Layers3, LayoutDashboard, Lightbulb, LogIn, LogOut, Menu, Moon, Radio, Settings2, ShieldCheck, Sun, Tag, TriangleAlert, UserCog, Workflow, Wrench, type LucideIcon } from 'lucide-react';
import { usePreferences } from './context';
import { setLocale, useLocale, useT } from '../lib/i18n';
import { Modal } from '../components/ui';
import { useBacktestEnabled, useDevMode, useVersions } from '../data/system-api';
import { setAnalyticsNamespace, useAnalyticsNamespace } from '../data/namespace';
import { opsApi } from '../data/ops-api';
import { useLiveEvents, useLiveState } from '../data/live-events';
import { allowed, pageAccess, signInHref, useAuth, type Principal } from '../data/auth-api';
import { AccessRequired } from '../features/system/access';
import { usePublicationSummary } from '../data/publication-api';
import '../features/public-site/nav-count.css';

/** One sidebar link; `dev` links exist only in dev mode, `backtest` links require backtests enabled, `end` matches the path exactly. */
interface NavItem { path: string; label: string; icon: LucideIcon; dev?: boolean; backtest?: boolean; end?: boolean }
/** A titled group of links (plan v0.4 section 3.6: Collection / Processing). */
interface NavSection { title?: string; items: NavItem[] }

/** One operator sidebar (plan v0.6 section 3.4): analysis first, then collection and processing in data-flow order. */
const sections: NavSection[] = [
  { items: [{ path: '/admin', label: 'Overview', icon: LayoutDashboard, end: true }] },
  { title: 'Analysis', items: [
    { path: '/admin/insights', label: 'Insights', icon: ChartPie },
    { path: '/admin/topics', label: 'Topics', icon: Layers3 },
    { path: '/admin/trends', label: 'Trends', icon: ChartNoAxesCombined },
    { path: '/admin/items', label: 'Items', icon: Database },
    { path: '/admin/public', label: 'Public site', icon: Globe },
  ] },
  { title: 'Collection', items: [
    { path: '/admin/scrapers', label: 'Scrapers', icon: Radio },
    { path: '/admin/keyword-proposals', label: 'Keyword proposals', icon: Lightbulb },
  ] },
  { title: 'Processing', items: [
    { path: '/admin/processing', label: 'Runs', icon: Workflow, end: true },
    { path: '/admin/processing/kafka', label: 'Kafka input', icon: Inbox },
    { path: '/admin/processing/documents', label: 'Documents', icon: FileText },
    { path: '/admin/processing/configuration', label: 'Configuration', icon: Wrench },
    { path: '/admin/processing/backtests', label: 'Backtests', icon: History, backtest: true },
  ] },
  { title: 'System', items: [
    { path: '/admin/system', label: 'Settings', icon: Settings2, end: true },
    { path: '/admin/system/access', label: 'Access', icon: UserCog },
    { path: '/admin/system/backup', label: 'Backup', icon: DatabaseBackup },
    { path: '/admin/system/notifications', label: 'Notifications', icon: Bell },
    { path: '/admin/system/dev', label: 'Dev tools', icon: FlaskRound, dev: true },
  ] },
];
/** Pages whose data comes from the selected namespace (live or one backtest series). */
const analysisPaths = ['/admin/insights', '/admin/topics', '/admin/trends', '/admin/items'];

/** Sidebar badge with the number of topics waiting for public site review; hidden when there are none. */
function PendingReviewCount() {
  const summary = usePublicationSummary(), t = useT();
  const pending = summary.data?.pending ?? 0;
  return pending > 0 ? <span className="nav-count" title={t('Pending review')}>{pending}</span> : null;
}

/** Render route-based navigation; dev-only and disabled backtest links stay hidden. */
function Sidebar({ close }: { close?: () => void }) {
  const dev = useDevMode(), backtest = useBacktestEnabled(), versions = useVersions(), { principal } = useAuth(), t = useT();
  // Links the visitor may not open stay hidden; the server still checks every request.
  const visible = (item: NavItem) => (!item.dev || dev) && (!item.backtest || backtest) && allowed(pageAccess(item.path), principal ?? null);
  return <>
    <nav className="side-nav" aria-label={t('Navigation')}>
      {sections.filter(section => section.items.some(visible)).map((section, index) => <div className="side-section" key={section.title ?? index}>
        {section.title && <span className="side-section-title">{t(section.title)}</span>}
        {section.items.filter(visible).map(item => <NavLink onClick={close} key={item.path} to={item.path} end={item.end}>
          <item.icon size={17}/><span>{t(item.label)}</span>{item.dev && <span className="dev-tag">dev</span>}{item.path === '/admin/public' && <PendingReviewCount/>}<ChevronRight size={13} className="nav-chevron"/>
        </NavLink>)}
      </div>)}
    </nav>
    <div className={`sidebar-footer ${versions.mismatch ? 'version-mismatch' : ''}`}
      title={`Dashboard ${versions.dashboard}${versions.server ? `, server ${versions.server}` : ''}`}>
      {versions.mismatch ? <TriangleAlert size={14}/> : <Tag size={14}/>}
      <span>{t('Version')} {versions.dashboard}{versions.mismatch && <small className="block">server {versions.server}</small>}</span>
    </div>
  </>;
}

/**
 * Account control at the top right (plan v0.8 3.15): a Sign in button for visitors, otherwise the signed-in
 * email and role with a small menu (Access for admins, Sign out). Hidden in demo mode, where there is no server.
 */
function AccountMenu() {
  const { mode } = usePreferences(), { principal, signOut } = useAuth(), { pathname, search } = useLocation(), t = useT();
  const menu = useRef<HTMLDetailsElement>(null);
  // Close the menu on any click outside it or on navigation, like a native menu.
  useEffect(() => {
    const close = (event: MouseEvent) => { if (menu.current && !menu.current.contains(event.target as Node)) menu.current.removeAttribute('open'); };
    document.addEventListener('click', close);
    return () => document.removeEventListener('click', close);
  }, []);
  useEffect(() => { menu.current?.removeAttribute('open'); }, [pathname]);
  if (mode === 'demo' || principal === undefined) return null;
  if (!principal) return <a className="button primary account-signin" href={signInHref(pathname + search)}><LogIn size={15}/><span>{t('Sign in')}</span></a>;
  const dev = principal.kind === 'dev', name = dev ? t('Sign-in off') : principal.email, role = principal.role === 'ADMIN' ? t('Admin') : t('Viewer');
  return <details className="account-menu" ref={menu}>
    <summary aria-label={`Account: ${name} (${role})`} title={`${name} (${role})`}>
      <Avatar principal={principal}/>
      {principal.role === 'ADMIN' && <span className="account-badge" aria-hidden="true"><ShieldCheck size={9} strokeWidth={3}/></span>}
    </summary>
    <div className="account-popover" role="menu">
      <div className="account-who">
        <Avatar principal={principal}/>
        <div><strong>{name}</strong><small>{dev ? 'AUTH_MODE=off on this server' : t('Signed in with Google')}</small>
          <span className={`account-role ${principal.role === 'ADMIN' ? 'admin' : ''}`}>{role}</span></div>
      </div>
      {principal.role === 'ADMIN' && <Link role="menuitem" to="/admin/system/access"><UserCog size={15}/>{t('Access')}</Link>}
      {principal.kind === 'user' && <button role="menuitem" type="button" onClick={() => { void signOut(); }}><LogOut size={15}/>{t('Sign out')}</button>}
    </div>
  </details>;
}

/** The Google profile picture, or the first letter when there is none or it fails to load. */
function Avatar({ principal }: { principal: Principal }) {
  const [broken, setBroken] = useState(false);
  const letter = principal.kind === 'dev' ? 'D' : principal.email[0].toUpperCase();
  return principal.picture && !broken
    // no-referrer: Google's image host refuses some requests that carry a referrer.
    ? <img className="account-avatar" src={principal.picture} alt="" referrerPolicy="no-referrer" onError={() => setBroken(true)}/>
    : <span className="account-avatar" aria-hidden="true">{letter}</span>;
}

/** Render the page, or explain why the visitor may not open it. */
function GuardedOutlet() {
  const { pathname, search } = useLocation(), { principal } = useAuth();
  if (principal === undefined) return <div className="loading" role="status">Checking sign-in…</div>;
  const access = pageAccess(pathname);
  if (!allowed(access, principal)) return <AccessRequired signedIn={principal !== null} path={pathname + search}/>;
  return <Outlet/>;
}

/**
 * Data source of the analysis pages when backtests are enabled: live data or one backtest series.
 * `?namespace=<series>` in the URL (the Backtests page links this way) selects a series.
 */
function NamespaceBar() {
  const backtest = useBacktestEnabled(), namespace = useAnalyticsNamespace(), [params] = useSearchParams(), { principal } = useAuth(), t = useT();
  const requested = params.get('namespace');
  useEffect(() => { if (backtest && requested !== null) setAnalyticsNamespace(requested); }, [backtest, requested]);
  // Listing backtest series needs a signed-in role; visitors always see live data.
  const series = useQuery({ queryKey: ['pipeline', 'backtests'], queryFn: ({ signal }) => opsApi.backtests(signal), enabled: backtest && !!principal });
  if (!backtest || !principal) return null;
  return <div className={`namespace-bar ${namespace ? 'series' : ''}`} role="region" aria-label="Data source">
    <label htmlFor="namespace-select">{t('Data')}</label>
    <select id="namespace-select" value={namespace ?? ''} onChange={event => setAnalyticsNamespace(event.target.value || null)}>
      <option value="">{t('Live')}</option>
      {namespace && !series.data?.some(item => item.name === namespace) && <option value={namespace}>{namespace}</option>}
      {series.data?.map(item => <option key={item.id} value={item.name}>Backtest: {item.name} ({item.completed}/{item.total})</option>)}
    </select>
    {namespace && <span>{t('Viewing backtest series')} <strong>{namespace}</strong>, {t('not live data.')}</span>}
  </div>;
}

/** State of the server event stream: data on screen updates by itself only while it is live. */
function LiveIndicator() {
  const state = useLiveState(), t = useT();
  const label = t({ off: 'Offline', connecting: 'Connecting…', live: 'Live', reconnecting: 'Reconnecting…' }[state]);
  return <span className={`live-pill ${state}`} role="status" title={state === 'live' ? 'The server pushes changes; pages update without refreshing.' : 'Changes are not pushed right now; the stream reconnects by itself.'}><span aria-hidden="true"/>{label}</span>;
}

/**
 * Provide the responsive application shell and theme switch.
 *
 * Live data is the default and needs no marker; synthetic demo mode is flagged once in the top bar
 * and links to System, where the data mode is changed. Dev mode (ADR-0020) is flagged by a DEV pill.
 */
export function AppLayout() {
  const { pathname } = useLocation(), { mode, theme, setTheme } = usePreferences(), [mobile, setMobile] = useState(false), dev = useDevMode();
  const locale = useLocale(), t = useT();
  const analysis = analysisPaths.some(path => pathname === path || pathname.startsWith(`${path}/`));
  const client = useQueryClient(), { principal } = useAuth();
  // The event stream needs a signed-in role; visitors see public pages without live updates.
  useLiveEvents(client, mode === 'hybrid' && !!principal);
  return <div className="app-shell">
    <a className="skip-link" href="#main-content">{t('Skip to content')}</a>
    <header className="topbar">
      <div className="brand-area">
        <button className="mobile-menu" aria-label={t('Open menu')} onClick={() => setMobile(true)}><Menu size={20}/></button>
        <Link className="brand" to="/admin">
          <span className="brand-mark" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 64 64" fill="none">
              <defs><linearGradient id="tg-admin-bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stopColor="#3b82f6"/><stop offset="100%" stopColor="#1d4ed8"/></linearGradient></defs>
              <rect width="64" height="64" rx="16" fill="url(#tg-admin-bg)"/>
              <path d="M13 44L26 31L35 39" stroke="#93c5fd" strokeWidth="7.2" strokeLinecap="round" strokeLinejoin="round"/>
              <path d="M35 39L49 20" stroke="#ffffff" strokeWidth="7.2" strokeLinecap="round" strokeLinejoin="round"/>
              <path d="M37 19H50V32" stroke="#ffffff" strokeWidth="6.8" strokeLinecap="round" strokeLinejoin="round"/>
              <circle cx="13" cy="44" r="3.6" fill="#fbbf24"/>
            </svg>
          </span>
          Trend Gì? Admin
        </Link>
      </div>
      <div className="topbar-right">
        {mode === 'hybrid' && principal && <LiveIndicator/>}
        {dev && <Link className="dev-pill" to="/admin/system" title="Dev mode: development-only features are enabled"><Wrench size={13}/>DEV</Link>}
        {mode === 'demo' && <Link className="demo-pill" to="/admin/system" title="Synthetic data; change the data mode in System"><FlaskConical size={13}/>{t('Demo data')}</Link>}
        <button type="button" className="lang-toggle" aria-label={t('Switch interface language')} title={t('Switch interface language')} onClick={() => setLocale(locale === 'en' ? 'vi' : 'en')}>
          <span className={locale === 'en' ? 'active' : ''}>EN</span>
          <span className="lang-sep" aria-hidden="true">/</span>
          <span className={locale === 'vi' ? 'active' : ''}>VI</span>
        </button>
        <button className="theme-toggle" aria-label={t(theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode')} onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>{theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}</button>
        <AccountMenu/>
      </div>
    </header>
    <div className="workspace">
      <aside className="sidebar"><Sidebar/></aside>
      <div className="content-column"><main className="app-main" id="main-content">{analysis && <NamespaceBar/>}<GuardedOutlet/></main></div>
    </div>
    <Modal open={mobile} onOpenChange={setMobile} title={t('Navigation')} description={t('Operator pages')}><Sidebar close={() => setMobile(false)}/></Modal>
  </div>;
}
