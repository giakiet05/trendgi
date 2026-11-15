import { useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { Activity, ChartNoAxesCombined, ChevronRight, Database, FlaskConical, Layers3, LayoutDashboard, Lightbulb, Menu, Moon, Radio, Settings2, Shield, SlidersHorizontal, Sun, Workflow } from 'lucide-react';
import { usePreferences } from './context';
import { Modal } from '../components/ui';

const userLinks = [
  { path: '/user/overview', label: 'Overview', icon: LayoutDashboard },
  { path: '/user/topics', label: 'Topics', icon: Layers3 },
  { path: '/user/trends', label: 'Trends', icon: ChartNoAxesCombined },
  { path: '/user/items', label: 'Explore items', icon: Database },
];
const adminLinks = [
  { path: '/admin/overview', label: 'Operations overview', icon: LayoutDashboard },
  { path: '/admin/scrapers', label: 'Scrapers', icon: Radio },
  { path: '/admin/runs', label: 'Scraper runs', icon: Activity },
  { path: '/admin/pipeline', label: 'Pipeline', icon: Workflow },
  { path: '/admin/keyword-proposals', label: 'Keyword proposals', icon: Lightbulb },
  { path: '/admin/system', label: 'System', icon: Settings2 },
];

/** Render route-based navigation; User/Admin are workspaces, not permissions. */
function Sidebar({ admin, close }: { admin: boolean; close?: () => void }) {
  return <>
    <nav className="side-nav" aria-label={admin ? 'Admin navigation' : 'User navigation'}>
      {(admin ? adminLinks : userLinks).map(item => <NavLink onClick={close} key={item.path} to={item.path}>
        <item.icon size={17}/><span>{item.label}</span><ChevronRight size={13} className="nav-chevron"/>
      </NavLink>)}
    </nav>
    <div className="sidebar-footer"><Shield size={14}/><span>Internal · No authentication</span></div>
  </>;
}

/**
 * Provide the responsive application shell and theme switch.
 *
 * Live data is the default and needs no marker; synthetic demo mode is flagged once in the top bar
 * and links to System, where the data mode is changed.
 */
export function AppLayout() {
  const { pathname } = useLocation(), admin = pathname.startsWith('/admin'), { mode, theme, setTheme } = usePreferences(), [mobile, setMobile] = useState(false);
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
        {mode === 'demo' && <Link className="demo-pill" to="/admin/system" title="Synthetic data; change the data mode in System"><FlaskConical size={13}/>Demo data</Link>}
        <button className="theme-toggle" aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'} onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>{theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}</button>
      </div>
    </header>
    <div className="workspace">
      <aside className="sidebar"><Sidebar admin={admin}/></aside>
      <div className="content-column"><main className="app-main" id="main-content"><Outlet/></main></div>
    </div>
    <Modal open={mobile} onOpenChange={setMobile} title="Navigation" description={admin ? 'Admin' : 'User'}><Sidebar admin={admin} close={() => setMobile(false)}/></Modal>
  </div>;
}
