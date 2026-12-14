import type { NodeBrief } from './memories';

export interface GraphAll {
  nodes: (NodeBrief & { depth: number; degree: number; redacted?: boolean })[];
  edges: { id: string; source: string; target: string; type: string }[];
  total: number;
  truncated: boolean;
  left_out: number;
  max_nodes: number;
  limit_ceiling: number;
  prefer: GraphPrefer;
  orphan_count: number;
  hidden_links: number;
  metadata_only: boolean;
}

export type GraphPrefer = 'connected' | 'recent' | 'weight';

export interface GraphNeighbourhood {
  focus: (NodeBrief & { content: string; degree: number; hidden_degree: number }) | null;
  nodes: (NodeBrief & { depth: number })[];
  edges: { id: string; source: string; target: string; type: string }[];
  hidden_count: number;
  cut_count: number;
  max_nodes: number;
  provenance: NodeBrief[];
  conflicts: NodeBrief[];
}

/** GET /api/graph. */
export interface GraphNode {
  id: string;
  content: string;
  stub: string;
  scope: string;
  weight: number;
  branch_type: string | null;
  owner_id: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  metadata?: Record<string, unknown> | null;
  parent_id?: string | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  /** "parent_child" or a relationship type. */
  type: string;
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** GET /api/graph/search. */
export interface SearchMatch {
  id: string;
  score: number;
}
