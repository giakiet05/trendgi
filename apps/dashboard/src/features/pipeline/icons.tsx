import type { ReactNode } from 'react';
import { Cpu, Download, FileText, Layers3, Lock, RefreshCw, Target, TrendingUp } from 'lucide-react';
import type { PipelineKind, PipelineStepName } from '../../data/contracts';

/** One icon per pipeline step, so a row of steps reads as a flow without its labels. */
export const stepIcons: Record<PipelineStepName, ReactNode> = {
  SEAL_INPUT: <Lock size={15}/>, INGEST: <Download size={15}/>, BUILD_DOCUMENTS: <FileText size={15}/>,
  EMBED_DOCUMENTS: <Cpu size={15}/>, DISCOVER_TOPICS: <Layers3 size={15}/>, EVALUATE_TRENDS: <TrendingUp size={15}/>,
};

/** One icon per run kind: pull new events, rebuild stored items, or evaluate at a chosen time. */
export const kindIcons: Record<PipelineKind, ReactNode> = {
  INGEST: <Download size={16}/>, REPROCESS: <RefreshCw size={16}/>, EVALUATE: <Target size={16}/>,
};
