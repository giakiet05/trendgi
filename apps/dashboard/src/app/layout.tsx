import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ChartNoAxesCombined, ChevronRight, Database, FileText, FlaskConical, History, Layers3, LayoutDashboard, Lightbulb, Menu, Moon, Radio, Settings2, Shield, SlidersHorizontal, Sun, Workflow, Wrench, type LucideIcon } from 'lucide-react';
import { usePreferences } from './context';
import { Modal } from '../components/ui';
import { useDevMode } from '../data/system-api';
import { setAnalyticsNamespace, useAnalyticsNamespace } from '../data/namespace';
import { opsApi } from '../data/ops-api';

/** One sidebar link; `dev` links exist only in dev mode, `end` matches the path exactly. */
interface NavItem { path: string; label: string; icon: LucideIcon; dev?: boolean; end?: boolean }
/** A titled group of links (plan v0.4 section 3.6: Collection / Processing). */
interface NavSection { title?: string; items: NavItem[] }

const userSections: NavSection[] = [{ items: [
  { path: '/user/overview', label: 'Overview', icon: LayoutDashboard },
  { path: '/user/topics', label: 'Topics', icon: Layers3 },
  { path: '/user/trends', label: 'Trends', icon: ChartNoAxesCombined },
  { path: '/user/items', label: 'Explore items', icon: Database },
] }];
const adminSections: NavSection[] = [
  { items: [{ path: '/admin/overview', label: 'Operations overview', icon: LayoutDashboard }] },
  { title: 'Collection', items: [
    { path: '/admin/scrapers', label: 'Scrapers', icon: Radio },
    { path: '/admin/keyword-proposals', label: 'Keyword proposals', icon: Lightbulb },
  ] },
  { title: 'Processing', items: [
    { path: '/admin/processing', label: 'Runs', icon: Workflow, end: true },
    { path: '/admin/processing/documents', label: 'Documents', icon: FileText },
    { path: '/admin/processing/configuration', label: 'Configuration', icon: Wrench },
    { path: '/admin/processing/backtests', label: 'Backtests', icon: History, dev: true },
  ] },
  { items: [{ path: '/admin/system', label: 'System', icon: Settings2 }] },
];

/** Render route-based navigation; User/Admin are workspaces, not permissions. Dev-only links are hidden in production mode. */
function Sidebar({ admin, close }: { admin: boolean; close?: () => void }) {
  const dev = useDevMode();
  return <>
    <nav className="side-nav" aria-label={admin ? 'Admin navigation' : 'User navigation'}>
      {(admin ? adminSections : userSections).map((section, index) => <div className="side-section" key={section.title ?? index}>
        {section.title && <span className="side-section-title">{section.title}</span>}
        {section.items.filter(item => !item.dev || dev).map(item => <NavLink onClick={close} key={item.path} to={item.path} end={item.end}>
          <item.icon size={17}/><span>{item.label}</span>{item.dev && <span className="dev-tag">dev</span>}<ChevronRight size={13} className="nav-chevron"/>
        </NavLink>)}
      </div>)}
    </nav>
    <div className="sidebar-footer"><Shield size={14}/><span>Internal · No authentication</span></div>
  </>;
}

/**
 * Data source of the user pages in dev mode: live data or one backtest series.
 * `?namespace=<series>` in the URL (the Backtests page links this way) selects a series.
 */
function NamespaceBar() {
  const dev = useDevMode(), namespace = useAnalyticsNamespace(), [params] = useSearchParams();
  const requested = params.get('namespace');
  useEffect(() => { if (dev && requested !== null) setAnalyticsNamespace(requested); }, [dev, requested]);
  const series = useQuery({ queryKey: ['pipeline', 'backtests'], queryFn: ({ signal }) => opsApi.backtests(signal), enabled: dev });
  if (!dev) return null;
  return <div className={`namespace-bar ${namespace ? 'series' : ''}`} role="region" aria-label="Data source">
    <label htmlFor="namespace-select">Data</label>
    <select id="namespace-select" value={namespace ?? ''} onChange={event => setAnalyticsNamespace(event.target.value || null)}>
      <option value="">Live</option>
      {namespace && !series.data?.some(item => item.name === namespace) && <option value={namespace}>{namespace}</option>}
      {series.data?.map(item => <option key={item.id} value={item.name}>Backtest: {item.name} ({item.completed}/{item.total})</option>)}
    </select>
    {namespace && <span>Viewing backtest series <strong>{namespace}</strong>, not live data.</span>}
  </div>;
}

/**
 * Provide the responsive application shell and theme switch.
 *
 * Live data is the default and needs no marker; synthetic demo mode is flagged once in the top bar
 * and links to System, where the data mode is changed. Dev mode (ADR-0020) is flagged by a DEV pill.
 */
export function AppLayout() {
  const { pathname } = useLocation(), admin = pathname.startsWith('/admin'), { mode, theme, setTheme } = usePreferences(), [mobile, setMobile] = useState(false), dev = useDevMode();
  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="topbar">
      <div className="brand-area">
        <button className="mobile-menu" aria-label="Open menu" onClick={() => setMobile(true)}><Menu size={20}/></button>
        <Link className="brand" to="/user/overview"><span className="brand-mark" aria-hidden="true"/>Socitrend</Link>
      </div>
      <nav className="workspace-switch" aria-label="Workspace">
        <NavLink to="/user/overview" className={!admin ? 'selected' : ''}><ChartNoAxesCombined size={15}/>User</NavLink>
        <NavLink to="/admin/overview" className={admin ? 'selected' : ''}><SlidersHorizontal size={15}/>Admin</NavLink>
      </nav>
      <div className="topbar-right">
        {dev && <Link className="dev-pill" to="/admin/system" title="Dev mode: development-only features are enabled"><Wrench size={13}/>DEV</Link>}
        {mode === 'demo' && <Link className="demo-pill" to="/admin/system" title="Synthetic data; change the data mode in System"><FlaskConical size={13}/>Demo data</Link>}
        <button className="theme-toggle" aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'} onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>{theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}</button>
      </div>
    </header>
    <div className="workspace">
      <aside className="sidebar"><Sidebar admin={admin}/></aside>
      <div className="content-column"><main className="app-main" id="main-content">{!admin && <NamespaceBar/>}<Outlet/></main></div>
    </div>
    <Modal open={mobile} onOpenChange={setMobile} title="Navigation" description={admin ? 'Admin' : 'User'}><Sidebar admin={admin} close={() => setMobile(false)}/></Modal>
  </div>;
}
