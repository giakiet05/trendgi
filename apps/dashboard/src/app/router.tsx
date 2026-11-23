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
const Item=lazy(()=>import('../features/items/pages').then(m=>({default:m.ItemDetailPage})));
const Scrapers=lazy(()=>import('../features/scrapers/pages').then(m=>({default:m.ScrapersPage})));
const Scraper=lazy(()=>import('../features/scrapers/pages').then(m=>({default:m.ScraperDetailPage})));
const Runs=lazy(()=>import('../features/scrapers/runs').then(m=>({default:m.RunsPage})));
const Run=lazy(()=>import('../features/scrapers/runs').then(m=>({default:m.RunDetailPage})));
const Pipeline=lazy(()=>import('../features/pipeline/pages').then(m=>({default:m.PipelinePage})));
const PipelineDocuments=lazy(()=>import('../features/pipeline/documents').then(m=>({default:m.DocumentsPage})));
const PipelineDocument=lazy(()=>import('../features/pipeline/documents').then(m=>({default:m.DocumentPage})));
const PipelineRun=lazy(()=>import('../features/pipeline/pages').then(m=>({default:m.PipelineRunPage})));
const KeywordProposals=lazy(()=>import('../features/proposals/page').then(m=>({default:m.KeywordProposalsPage})));
const System=lazy(()=>import('../features/system/page').then(m=>({default:m.SystemPage})));
const Backtests=lazy(()=>import('../features/pipeline/backtests').then(m=>({default:m.BacktestsPage})));
const ProcessingConfig=lazy(()=>import('../features/pipeline/config').then(m=>({default:m.ProcessingConfigPage})));


/** Render a recoverable error screen without showing stack traces or raw payloads. */
function RouteError() { const error=useRouteError();return <div className="fatal-error"><h1>Unable to open this page</h1><ErrorBox error={error instanceof Error?new Error('The displayed data is invalid or a resource could not be loaded.'):null}/><p>Reload this page. If the demo store is invalid, reset it before continuing.</p><div className="row-actions"><Button onClick={()=>window.location.reload()}>Reload</Button><Button variant="secondary" onClick={()=>{resetDemo();window.location.assign('/user/overview');}}>Reset demo data</Button><Link className="text-link" to="/user/overview">Back to overview</Link></div></div>; }

/** Split route modules while retaining a coherent accessible loading boundary. */
function AppFrame() { return <Suspense fallback={<div className="loading" role="status">Loading workspace…</div>}><AppLayout/></Suspense>; }

export const router=createBrowserRouter([{path:'/',element:<AppFrame/>,errorElement:<RouteError/>,children:[
  {index:true,element:<Navigate replace to="/user/overview"/>},
  {path:'user',element:<Navigate replace to="/user/overview"/>},{path:'admin',element:<Navigate replace to="/admin/overview"/>},
  {path:'user/overview',element:<UserOverview/>},{path:'user/trends',element:<Trends/>},{path:'user/trends/:id',element:<Trend/>},{path:'user/topics',element:<Topics/>},{path:'user/topics/:id',element:<Topic/>},{path:'user/items',element:<Items/>},{path:'user/items/:id',element:<Item/>},
  {path:'admin/overview',element:<AdminOverview/>},{path:'admin/scrapers',element:<Scrapers/>},{path:'admin/scrapers/runs',element:<Runs/>},{path:'admin/scrapers/runs/:id',element:<Run/>},{path:'admin/scrapers/:source',element:<Scraper/>},
  {path:'admin/processing',element:<Pipeline/>},{path:'admin/processing/runs/:id',element:<PipelineRun/>},{path:'admin/processing/documents',element:<PipelineDocuments/>},{path:'admin/processing/documents/:id',element:<PipelineDocument/>},{path:'admin/processing/backtests',element:<Backtests/>},{path:'admin/processing/configuration',element:<ProcessingConfig/>},
  {path:'admin/runs/*',element:<MovedTo from="/admin/runs" to="/admin/scrapers/runs"/>},{path:'admin/pipeline/*',element:<MovedTo from="/admin/pipeline" to="/admin/processing"/>},{path:'admin/processor/*',element:<Navigate replace to="/admin/processing"/>},
  {path:'admin/keyword-proposals',element:<KeywordProposals/>},{path:'admin/system',element:<System/>},
  {path:'*',element:<Empty title="Page not found" action={<Link className="button primary" to="/user/overview">Back to overview</Link>}/>},
]}]);
