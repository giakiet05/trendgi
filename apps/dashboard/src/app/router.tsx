import { lazy, Suspense } from 'react';
import { createBrowserRouter, Link, Navigate, useRouteError } from 'react-router';
import { MovedTo } from './moved';
import { AppLayout } from './layout';
import { Button, Empty, ErrorBox } from '../components/ui';
import { resetDemo } from '../data/demo-store';

const UserOverview=lazy(()=>import('../features/overview/user-overview').then(m=>({default:m.UserOverview})));
const AdminOverview=lazy(()=>import('../features/overview/admin-overview').then(m=>({default:m.AdminOverview})));
const Trends=lazy(()=>import('../features/trends/pages').then(m=>({default:m.TrendsPage})));
const Trend=lazy(()=>import('../features/trends/pages').then(m=>({default:m.TrendDetailPage})));
const Topics=lazy(()=>import('../features/topics/pages').then(m=>({default:m.TopicsPage})));
const Topic=lazy(()=>import('../features/topics/pages').then(m=>({default:m.TopicDetailPage})));
const Items=lazy(()=>import('../features/items/pages').then(m=>({default:m.ItemsPage})));
const PublicSite=lazy(()=>import('../features/public-site/page').then(m=>({default:m.PublicSitePage})));
const Item=lazy(()=>import('../features/items/pages').then(m=>({default:m.ItemDetailPage})));
const Scrapers=lazy(()=>import('../features/scrapers/pages').then(m=>({default:m.ScrapersPage})));
const Scraper=lazy(()=>import('../features/scrapers/pages').then(m=>({default:m.ScraperDetailPage})));
const Runs=lazy(()=>import('../features/scrapers/runs').then(m=>({default:m.RunsPage})));
const Run=lazy(()=>import('../features/scrapers/runs').then(m=>({default:m.RunDetailPage})));
const Pipeline=lazy(()=>import('../features/pipeline/pages').then(m=>({default:m.PipelinePage})));
const KafkaInput=lazy(()=>import('../features/pipeline/kafka').then(m=>({default:m.KafkaInputPage})));
const PipelineDocuments=lazy(()=>import('../features/pipeline/documents').then(m=>({default:m.DocumentsPage})));
const PipelineDocument=lazy(()=>import('../features/pipeline/documents').then(m=>({default:m.DocumentPage})));
const PipelineRun=lazy(()=>import('../features/pipeline/pages').then(m=>({default:m.PipelineRunPage})));
const KeywordProposals=lazy(()=>import('../features/proposals/page').then(m=>({default:m.KeywordProposalsPage})));
const System=lazy(()=>import('../features/system/page').then(m=>({default:m.SystemPage})));
const Backtests=lazy(()=>import('../features/pipeline/backtests').then(m=>({default:m.BacktestsPage})));
const Backup=lazy(()=>import('../features/system/backup').then(m=>({default:m.BackupPage})));
const BackupRun=lazy(()=>import('../features/system/backup-run').then(m=>({default:m.BackupRunPage})));
const Notifications=lazy(()=>import('../features/system/notifications').then(m=>({default:m.NotificationsPage})));
const DevTools=lazy(()=>import('../features/system/dev-tools').then(m=>({default:m.DevToolsPage})));
const ProcessingConfig=lazy(()=>import('../features/pipeline/config').then(m=>({default:m.ProcessingConfigPage})));
const Access=lazy(()=>import('../features/system/access').then(m=>({default:m.AccessPage})));
const Login=lazy(()=>import('../features/system/access').then(m=>({default:m.LoginPage})));
const Privacy=lazy(()=>import('../features/privacy/page').then(m=>({default:m.PrivacyPage})));


/** Render a recoverable error screen without showing stack traces or raw payloads. */
function RouteError() { const error=useRouteError();return <div className="fatal-error"><h1>Unable to open this page</h1><ErrorBox error={error instanceof Error?new Error('The displayed data is invalid or a resource could not be loaded.'):null}/><p>Reload this page. If the demo store is invalid, reset it before continuing.</p><div className="row-actions"><Button onClick={()=>window.location.reload()}>Reload</Button><Button variant="secondary" onClick={()=>{resetDemo();window.location.assign('/admin');}}>Reset demo data</Button><Link className="text-link" to="/admin">Back to overview</Link></div></div>; }

/** Split route modules while retaining a coherent accessible loading boundary. */
function AppFrame() { return <Suspense fallback={<div className="loading" role="status">Loading workspace…</div>}><AppLayout/></Suspense>; }

/**
 * Every operator page lives under `/admin` (plan v0.6, U7); the end-user dashboard will get its own area later.
 * Old `/user/...` links and renamed admin paths redirect, keeping the rest of the path and the query.
 */
export const router=createBrowserRouter([{path:'/',element:<AppFrame/>,errorElement:<RouteError/>,children:[
  {index:true,element:<Navigate replace to="/admin"/>},
  {path:'login',element:<Login/>},
  {path:'privacy',element:<Privacy/>},
  {path:'admin',element:<AdminOverview/>},
  {path:'admin/insights',element:<UserOverview/>},{path:'admin/trends',element:<Trends/>},{path:'admin/trends/:id',element:<Trend/>},{path:'admin/topics',element:<Topics/>},{path:'admin/topics/:id',element:<Topic/>},{path:'admin/items',element:<Items/>},{path:'admin/public',element:<PublicSite/>},{path:'admin/items/:id',element:<Item/>},
  {path:'admin/scrapers',element:<Scrapers/>},{path:'admin/scrapers/runs',element:<Runs/>},{path:'admin/scrapers/runs/:id',element:<Run/>},{path:'admin/scrapers/:source',element:<Scraper/>},
  {path:'admin/processing',element:<Pipeline/>},{path:'admin/processing/runs/:id',element:<PipelineRun/>},{path:'admin/processing/kafka',element:<KafkaInput/>},{path:'admin/processing/documents',element:<PipelineDocuments/>},{path:'admin/processing/documents/:id',element:<PipelineDocument/>},{path:'admin/processing/backtests',element:<Backtests/>},{path:'admin/processing/configuration',element:<ProcessingConfig/>},
  {path:'admin/keyword-proposals',element:<KeywordProposals/>},{path:'admin/system',element:<System/>},{path:'admin/system/access',element:<Access/>},{path:'admin/system/backup',element:<Backup/>},{path:'admin/system/backup/runs/:runId',element:<BackupRun/>},{path:'admin/system/notifications',element:<Notifications/>},{path:'admin/system/dev',element:<DevTools/>},
  {path:'admin/overview',element:<Navigate replace to="/admin"/>},
  {path:'user',element:<Navigate replace to="/admin/insights"/>},{path:'user/overview',element:<Navigate replace to="/admin/insights"/>},{path:'user/*',element:<MovedTo from="/user" to="/admin"/>},
  {path:'admin/runs/*',element:<MovedTo from="/admin/runs" to="/admin/scrapers/runs"/>},{path:'admin/pipeline/*',element:<MovedTo from="/admin/pipeline" to="/admin/processing"/>},{path:'admin/processor/*',element:<Navigate replace to="/admin/processing"/>},{path:'admin/system/archive/*',element:<MovedTo from="/admin/system/archive" to="/admin/system/backup"/>},
  {path:'*',element:<Empty title="Page not found" action={<Link className="button primary" to="/admin">Back to overview</Link>}/>},
]}]);
