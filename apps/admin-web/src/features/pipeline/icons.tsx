import type { ReactNode } from 'react';
import { Archive, Cpu, Download, ScanText, FileSearch, FileText, Funnel, GitMerge, Layers3, ListChecks, Lock, Radar, RefreshCw, ShieldCheck, Sparkles, Target, TrendingUp } from 'lucide-react';
import type { PipelineKind, PipelineStepName } from '../../data/contracts';

/** One icon per pipeline step, so a row of steps reads as a flow without its labels. */
export const stepIcons: Record<PipelineStepName, ReactNode> = {
  SEAL_INPUT: <Lock size={15}/>, STORE_OBSERVATIONS: <Download size={15}/>, EXTRACT_OCR: <ScanText size={15}/>, BUILD_DOCUMENTS: <FileText size={15}/>,
  SELECT_DOCUMENTS: <ListChecks size={15}/>, EMBED_DOCUMENTS: <Cpu size={15}/>, FILTER_OFF_QUERY: <Funnel size={15}/>,
  CLUSTER_DOCUMENTS: <Layers3 size={15}/>, MATCH_TOPICS: <GitMerge size={15}/>, REVIEW_TOPICS: <ShieldCheck size={15}/>, ANALYZE_TOPICS: <Sparkles size={15}/>,
  DETECT_TRENDS: <Radar size={15}/>, UPDATE_TRENDS: <TrendingUp size={15}/>,
  EVALUATE_TRENDS: <TrendingUp size={15}/>, ANALYZE_TRENDS: <FileSearch size={15}/>, DISCOVER_TOPICS: <Archive size={15}/>,
};

/** One icon per run kind: pull new events, rebuild stored items, or evaluate at a chosen time. */
export const kindIcons: Record<PipelineKind, ReactNode> = {
  INGEST: <Download size={16}/>, REPROCESS: <RefreshCw size={16}/>, EVALUATE: <Target size={16}/>,
};
