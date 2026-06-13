// WorkflowCanvas.tsx — Visual drag-and-connect workflow editor built on React Flow.
// Lets operators author workflows by placing and connecting node cards on a canvas
// instead of filling out a sequential step-list form.

import React, { useCallback, useState, useRef, useEffect } from 'react';
import {
  ReactFlow,
  ReactFlowProvider,
  useNodesState,
  useEdgesState,
  addEdge,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  type NodeProps,
  type Node,
  type Edge,
  type Connection,
  type ReactFlowInstance,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type {
  Workflow,
  WorkflowGraph,
  WorkflowNode,
  WorkflowDraftInput,
  WorkflowStepInput,
  AgentRecord,
} from '../../types';

// ── Layout constants ───────────────────────────────────────────────────────────

/** Horizontal center of the main execution spine on initial load. */
const SPINE_X_POSITION = 250;
/** Horizontal offset for the "ready" branch column. */
const READY_LANE_X_POSITION = 580;
/** Horizontal offset for the "not ready" branch column. */
const NOT_READY_LANE_X_POSITION = -80;
/** Vertical distance between successive nodes in the same lane. */
const NODE_VERTICAL_SPACING = 140;

// ── Node data type ─────────────────────────────────────────────────────────────

/** Data payload stored in each React Flow canvas node. */
export interface CanvasNodeData extends Record<string, unknown> {
  label: string;
  kind: WorkflowNode['kind'];
  agentId: string | null;
}

// ── Shared connection handle styles ───────────────────────────────────────────

const CONNECTION_HANDLE_STYLE: React.CSSProperties = {
  width: 8,
  height: 8,
  background: 'rgba(100,116,139,0.6)',
  border: '1px solid rgba(100,116,139,0.4)',
};

// ── Custom canvas node components ─────────────────────────────────────────────
// Each node mirrors the visual identity of WorkflowNodeCard in WorkflowViewer.tsx
// and exposes top (target) + bottom (source) connection handles.

/** Agent node — represents an LLM reasoning step with the read → decide → write indicator. */
function AgentCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as CanvasNodeData;
  return (
    <div className={[
      'flex flex-col px-4 py-3 rounded-xl border min-w-[13rem] cursor-grab',
      selected
        ? 'border-cyan-400/80 bg-cyan-900/40 shadow-lg shadow-cyan-500/10'
        : 'border-cyan-500/40 bg-cyan-950/30 hover:border-cyan-400/60 hover:bg-cyan-900/20',
    ].join(' ')}>
      <Handle type="target" position={Position.Top} style={CONNECTION_HANDLE_STYLE} />
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-cyan-400 text-base shrink-0" aria-hidden>◉</span>
          <span className="text-sm font-semibold text-cyan-100">{nodeData.label || 'Agent'}</span>
        </div>
        <span className="text-[9px] uppercase tracking-widest text-cyan-400/50 font-medium shrink-0">AI Agent</span>
      </div>
      {/* The read → decide → write indicator preserved from the read-only view */}
      <div className="mt-2 flex items-center gap-1 text-[10px] font-mono select-none" aria-label="Agent reasoning cycle">
        <span className="px-1.5 py-0.5 rounded bg-cyan-400/10 border border-cyan-400/20 text-cyan-300/80">read</span>
        <span className="text-cyan-400/35">→</span>
        <span className="px-1.5 py-0.5 rounded bg-cyan-400/10 border border-cyan-400/20 text-cyan-300/80">decide</span>
        <span className="text-cyan-400/35">→</span>
        <span className="px-1.5 py-0.5 rounded bg-cyan-400/10 border border-cyan-400/20 text-cyan-300/80">write</span>
        <span className="text-cyan-400/40 ml-0.5">↺</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={CONNECTION_HANDLE_STYLE} />
    </div>
  );
}

/** Function node — deterministic step with no LLM reasoning. */
function FunctionCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as CanvasNodeData;
  return (
    <div className={[
      'flex items-center gap-3 px-4 py-2.5 rounded-xl border min-w-[11rem] cursor-grab',
      selected
        ? 'border-emerald-400/80 bg-emerald-900/40 shadow-lg shadow-emerald-500/10'
        : 'border-emerald-500/35 bg-emerald-950/30 hover:border-emerald-400/60',
    ].join(' ')}>
      <Handle type="target" position={Position.Top} style={CONNECTION_HANDLE_STYLE} />
      <span className="text-emerald-400 text-base shrink-0" aria-hidden>⚙</span>
      <div className="flex flex-col">
        <span className="text-sm font-medium text-emerald-100">{nodeData.label || 'Function'}</span>
        <span className="text-[9px] uppercase tracking-widest text-emerald-400/50">Function</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={CONNECTION_HANDLE_STYLE} />
    </div>
  );
}

/** HITL gate node — pauses the workflow until a human approves. */
function HitlGateCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as CanvasNodeData;
  return (
    <div className={[
      'flex items-center gap-3 px-5 py-2.5 rounded-2xl border-2 min-w-[11rem] cursor-grab',
      selected
        ? 'border-blue-400/80 bg-blue-900/40 shadow-lg shadow-blue-500/10'
        : 'border-blue-400/40 bg-blue-950/30 hover:border-blue-400/70',
    ].join(' ')}>
      <Handle type="target" position={Position.Top} style={CONNECTION_HANDLE_STYLE} />
      <span className="text-blue-400 text-base shrink-0" aria-hidden>⏸</span>
      <div className="flex flex-col">
        <span className="text-sm font-semibold text-blue-100">{nodeData.label || 'Human Decision'}</span>
        <span className="text-[9px] uppercase tracking-widest text-blue-400/50">Human decision</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={CONNECTION_HANDLE_STYLE} />
    </div>
  );
}

/** Watcher node — passively listens for an external event without blocking. */
function WatcherCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as CanvasNodeData;
  return (
    <div className={[
      'flex items-center gap-3 px-4 py-2.5 rounded-xl border border-dashed min-w-[11rem] cursor-grab',
      selected
        ? 'border-orange-400/80 bg-orange-900/30 shadow-lg shadow-orange-500/10'
        : 'border-orange-400/40 bg-orange-950/20 hover:border-orange-400/70',
    ].join(' ')}>
      <Handle type="target" position={Position.Top} style={CONNECTION_HANDLE_STYLE} />
      <span className="text-orange-400 text-base shrink-0" aria-hidden>◎</span>
      <div className="flex flex-col">
        <span className="text-sm font-medium text-orange-100">{nodeData.label || 'Watcher'}</span>
        <span className="text-[9px] uppercase tracking-widest text-orange-400/50">Watcher</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={CONNECTION_HANDLE_STYLE} />
    </div>
  );
}

/** Connector node — pure API call with no logic or model reasoning. */
function ConnectorCanvasNode({ data, selected }: NodeProps) {
  const nodeData = data as CanvasNodeData;
  return (
    <div className={[
      'flex items-center gap-3 px-4 py-2.5 rounded-xl border min-w-[11rem] cursor-grab',
      selected
        ? 'border-violet-400/80 bg-violet-900/40 shadow-lg shadow-violet-500/10'
        : 'border-violet-500/35 bg-violet-950/30 hover:border-violet-400/60',
    ].join(' ')}>
      <Handle type="target" position={Position.Top} style={CONNECTION_HANDLE_STYLE} />
      <span className="text-violet-400 text-base shrink-0" aria-hidden>⇄</span>
      <div className="flex flex-col">
        <span className="text-sm font-medium text-violet-100">{nodeData.label || 'Connector'}</span>
        <span className="text-[9px] uppercase tracking-widest text-violet-400/50">Connector</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={CONNECTION_HANDLE_STYLE} />
    </div>
  );
}

/** Stable node-type registry passed to React Flow.
 *  Must be defined outside any component so React Flow doesn't see a new object on each render. */
const CANVAS_NODE_TYPES = {
  agent: AgentCanvasNode,
  function: FunctionCanvasNode,
  hitl_gate: HitlGateCanvasNode,
  watcher: WatcherCanvasNode,
  connector: ConnectorCanvasNode,
};

// ── Per-kind minimap colour ────────────────────────────────────────────────────

const MINIMAP_NODE_COLORS: Record<string, string> = {
  agent:     '#22d3ee',
  function:  '#34d399',
  hitl_gate: '#60a5fa',
  watcher:   '#fb923c',
  connector: '#a78bfa',
};

// ── Conversion: WorkflowGraph → canvas elements ───────────────────────────────

/** Converts a saved WorkflowGraph into React Flow nodes and edges.
 *  Gate and terminal nodes are omitted — they are auto-generated by the backend
 *  and should not appear in the editable canvas. */
export function convertWorkflowToCanvasElements(
  graph: WorkflowGraph,
): [Node<CanvasNodeData>[], Edge[]] {
  const isEditableKind = (kind: string) =>
    ['agent', 'function', 'hitl_gate', 'watcher', 'connector'].includes(kind);

  const editableNodes = graph.nodes.filter((n) => isEditableKind(n.kind));
  const spineNodes     = editableNodes.filter((n) => n.lane === 'spine');
  const readyNodes     = editableNodes.filter((n) => n.lane === 'ready');
  const notReadyNodes  = editableNodes.filter((n) => n.lane === 'not_ready');
  const branchStartY   = spineNodes.length * NODE_VERTICAL_SPACING;

  const flowNodes: Node<CanvasNodeData>[] = [
    ...spineNodes.map((node, index) => ({
      id: node.nodeId,
      type: node.kind,
      position: { x: SPINE_X_POSITION, y: index * NODE_VERTICAL_SPACING },
      data: { label: node.label, kind: node.kind, agentId: node.agentId },
    })),
    ...readyNodes.map((node, index) => ({
      id: node.nodeId,
      type: node.kind,
      position: { x: READY_LANE_X_POSITION, y: branchStartY + index * NODE_VERTICAL_SPACING },
      data: { label: node.label, kind: node.kind, agentId: node.agentId },
    })),
    ...notReadyNodes.map((node, index) => ({
      id: node.nodeId,
      type: node.kind,
      position: { x: NOT_READY_LANE_X_POSITION, y: branchStartY + index * NODE_VERTICAL_SPACING },
      data: { label: node.label, kind: node.kind, agentId: node.agentId },
    })),
  ];

  const editableNodeIds = new Set(editableNodes.map((n) => n.nodeId));
  const flowEdges: Edge[] = graph.edges
    .filter((e) => editableNodeIds.has(e.source) && editableNodeIds.has(e.target))
    .map((edge, index) => ({
      id: `e-${index}`,
      source: edge.source,
      target: edge.target,
      label: edge.label || undefined,
      style: { stroke: 'rgba(100,116,139,0.5)' },
      labelStyle: { fill: 'rgba(156,163,175,1)', fontSize: 10 },
      labelBgStyle: { fill: 'rgba(17,24,39,0.8)' },
    }));

  return [flowNodes, flowEdges];
}

/** Builds canvas nodes and edges from an ordered WorkflowDraftInput (Flowbot draft signal).
 *  Steps are laid out sequentially on the spine with connecting edges. */
export function buildCanvasFromDraftInput(
  draftInput: WorkflowDraftInput,
  agentsByIdMap: Record<string, AgentRecord>,
): [Node<CanvasNodeData>[], Edge[]] {
  const steps: WorkflowStepInput[] = draftInput.steps?.length
    ? draftInput.steps
    : draftInput.workerAgentIds.map((agentId) => ({
        kind: 'agent' as const,
        label: agentsByIdMap[agentId]?.name ?? agentId,
        agentId,
      }));

  const flowNodes: Node<CanvasNodeData>[] = steps.map((step, index) => ({
    id: `draft-${index}`,
    type: step.kind,
    position: { x: SPINE_X_POSITION, y: index * NODE_VERTICAL_SPACING },
    data: {
      label: step.label || (step.agentId ? (agentsByIdMap[step.agentId]?.name ?? step.agentId) : step.kind),
      kind: step.kind,
      agentId: step.agentId ?? null,
    },
  }));

  const flowEdges: Edge[] = steps.slice(1).map((_, index) => ({
    id: `draft-edge-${index}`,
    source: `draft-${index}`,
    target: `draft-${index + 1}`,
    style: { stroke: 'rgba(100,116,139,0.5)' },
  }));

  return [flowNodes, flowEdges];
}

// ── Conversion: canvas → API step list ────────────────────────────────────────

/** Walks the canvas graph topologically (breadth-first from root nodes) to produce an
 *  ordered WorkflowStepInput list for the save API.
 *  Disconnected nodes are appended at the end, sorted by their y-position. */
export function extractWorkflowSteps(
  nodes: Node[],
  edges: Edge[],
): WorkflowStepInput[] {
  // Count how many edges point INTO each node to identify root nodes
  const incomingEdgeCount = new Map<string, number>(nodes.map((n) => [n.id, 0]));
  for (const edge of edges) {
    incomingEdgeCount.set(edge.target, (incomingEdgeCount.get(edge.target) ?? 0) + 1);
  }

  const visited = new Set<string>();
  const orderedNodes: Node[] = [];
  // Sort root nodes (no incoming edges) by y-position so the canvas top-to-bottom visual
  // order maps to execution order when the user hasn't drawn explicit connecting edges.
  const bfsQueue = nodes
    .filter((n) => (incomingEdgeCount.get(n.id) ?? 0) === 0)
    .sort((a, b) => a.position.y - b.position.y);

  while (bfsQueue.length > 0) {
    const currentNode = bfsQueue.shift()!;
    if (visited.has(currentNode.id)) continue;
    visited.add(currentNode.id);
    orderedNodes.push(currentNode);

    const successors = edges
      .filter((e) => e.source === currentNode.id)
      .map((e) => nodes.find((n) => n.id === e.target))
      .filter((n): n is Node => n !== undefined && !visited.has(n.id));
    bfsQueue.push(...successors);
  }

  // Append any nodes disconnected from the main graph, sorted top-to-bottom
  const disconnectedNodes = nodes
    .filter((n) => !visited.has(n.id))
    .sort((a, b) => a.position.y - b.position.y);
  orderedNodes.push(...disconnectedNodes);

  return orderedNodes.map((node) => {
    // node.data is Record<string, unknown> at the base type; we cast to access our fields
    const canvasData = node.data as CanvasNodeData;
    return {
      kind: canvasData.kind as WorkflowStepInput['kind'],
      label: canvasData.label,
      agentId: canvasData.agentId ?? undefined,
    };
  });
}

// ── Node add palette ───────────────────────────────────────────────────────────

interface CanvasNodePaletteProps {
  availableWorkerAgents: AgentRecord[];
  onAddNode: (kind: WorkflowNode['kind'], label: string, agentId?: string) => void;
}

/** Left-panel palette — click a button to add a new step node to the canvas. */
function CanvasNodePalette({ availableWorkerAgents, onAddNode }: CanvasNodePaletteProps) {
  const [selectedAgentId, setSelectedAgentId] = useState('');

  function handleAddAgentNode() {
    const selectedAgent = availableWorkerAgents.find((a) => a.agentId === selectedAgentId);
    if (!selectedAgent) return;
    onAddNode('agent', selectedAgent.name, selectedAgent.agentId);
    setSelectedAgentId('');
  }

  const NON_AGENT_NODE_TYPES = [
    { kind: 'function'  as const, label: 'Function',  defaultLabel: 'New Function',   buttonClass: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20' },
    { kind: 'connector' as const, label: 'Connector', defaultLabel: 'New Connector',  buttonClass: 'bg-violet-500/10 border-violet-500/30 text-violet-300 hover:bg-violet-500/20' },
    { kind: 'hitl_gate' as const, label: 'HITL Gate', defaultLabel: 'Human Decision', buttonClass: 'bg-blue-500/10 border-blue-500/30 text-blue-300 hover:bg-blue-500/20' },
    { kind: 'watcher'   as const, label: 'Watcher',   defaultLabel: 'New Watcher',    buttonClass: 'bg-orange-500/10 border-orange-400/30 text-orange-300 hover:bg-orange-500/20' },
  ];

  return (
    <div className="space-y-3">
      <div className="text-[10px] uppercase tracking-wider text-gray-500">Add steps</div>
      <div className="flex gap-1.5">
        <select
          value={selectedAgentId}
          onChange={(e) => setSelectedAgentId(e.target.value)}
          className="flex-1 min-w-0 text-xs bg-gray-800 border border-gray-700 text-gray-300 rounded-lg px-2 py-1.5 focus:outline-none focus:ring-1 focus:ring-cyan-500"
        >
          <option value="">Select agent…</option>
          {availableWorkerAgents.map((agent) => (
            <option key={agent.agentId} value={agent.agentId}>{agent.name}</option>
          ))}
        </select>
        <button
          type="button"
          disabled={!selectedAgentId}
          onClick={handleAddAgentNode}
          className="px-2.5 py-1.5 rounded-lg text-xs bg-cyan-500/10 border border-cyan-500/30 text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-40 disabled:cursor-not-allowed whitespace-nowrap"
        >
          + Agent
        </button>
      </div>
      <div className="flex flex-col gap-1.5">
        {NON_AGENT_NODE_TYPES.map(({ kind, label, defaultLabel, buttonClass }) => (
          <button
            key={kind}
            type="button"
            onClick={() => onAddNode(kind, defaultLabel)}
            className={`px-3 py-1.5 rounded-lg text-xs border text-left ${buttonClass}`}
          >
            + {label}
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Metadata form ──────────────────────────────────────────────────────────────

interface MetadataFormProps {
  workflowName: string;
  workflowTrigger: string;
  workflowDescription: string;
  onNameChange: (value: string) => void;
  onTriggerChange: (value: string) => void;
  onDescriptionChange: (value: string) => void;
}

/** Name, trigger, and description fields for the workflow being authored. */
function WorkflowMetadataForm({
  workflowName,
  workflowTrigger,
  workflowDescription,
  onNameChange,
  onTriggerChange,
  onDescriptionChange,
}: MetadataFormProps) {
  const inputClass =
    'mt-1 w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';

  return (
    <div className="space-y-3">
      <div className="text-[10px] uppercase tracking-wider text-gray-500">Workflow details</div>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Name</span>
        <input
          value={workflowName}
          onChange={(e) => onNameChange(e.target.value)}
          placeholder="e.g. Incident Response"
          className={inputClass}
        />
      </label>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Run when…</span>
        <input
          value={workflowTrigger}
          onChange={(e) => onTriggerChange(e.target.value)}
          placeholder="e.g. A ServiceNow incident is filed"
          className={inputClass}
        />
      </label>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Description</span>
        <textarea
          value={workflowDescription}
          onChange={(e) => onDescriptionChange(e.target.value)}
          rows={2}
          className={`${inputClass} resize-none`}
        />
      </label>
    </div>
  );
}

// ── Main editor (inner) ────────────────────────────────────────────────────────

export interface WorkflowCanvasEditorProps {
  /** Existing workflow to edit; null opens a new empty canvas. */
  initialWorkflow: Workflow | null;
  /** Pre-populated draft from the Flowbot assistant; takes precedence over initialWorkflow nodes. */
  initialDraft?: WorkflowDraftInput | null;
  /** All registered agents for the agent picker in the palette. */
  availableAgents: AgentRecord[];
  /** Called when the operator saves; the caller owns the API round-trip. */
  onSave: (draftInput: WorkflowDraftInput) => Promise<void>;
  onCancel: () => void;
}

/** Inner canvas component — must be a child of ReactFlowProvider. */
function WorkflowCanvasInner({
  initialWorkflow,
  initialDraft,
  availableAgents,
  onSave,
  onCancel,
}: WorkflowCanvasEditorProps) {
  const [workflowName, setWorkflowName] = useState(initialDraft?.name ?? initialWorkflow?.name ?? '');
  const [workflowTrigger, setWorkflowTrigger] = useState(initialDraft?.trigger ?? initialWorkflow?.trigger ?? '');
  const [workflowDescription, setWorkflowDescription] = useState(initialDraft?.description ?? initialWorkflow?.description ?? '');
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const nodeIdCounter = useRef(1000); // Start high to avoid colliding with loaded node IDs
  const [reactFlowInstance, setReactFlowInstance] = useState<ReactFlowInstance | null>(null);

  const agentsByIdMap: Record<string, AgentRecord> = {};
  for (const agent of availableAgents) agentsByIdMap[agent.agentId] = agent;

  // Determine initial canvas state: Flowbot draft > existing workflow > empty
  const [seedNodes, seedEdges] = (() => {
    if (initialDraft) return buildCanvasFromDraftInput(initialDraft, agentsByIdMap);
    if (initialWorkflow) return convertWorkflowToCanvasElements(initialWorkflow.graphSpec);
    return [[], []] as [Node[], Edge[]];
  })();

  // Cast to Node[] (base type) so React Flow's OnNodesChange generic stays consistent.
  // We re-cast to CanvasNodeData when reading node.data in conversion utilities.
  const [nodes, setNodes, onNodesChange] = useNodesState(seedNodes as Node[]);
  const [edges, setEdges, onEdgesChange] = useEdgesState(seedEdges);

  // Keep the node ID counter ahead of any IDs already on the canvas
  useEffect(() => {
    nodeIdCounter.current = Math.max(nodeIdCounter.current, nodes.length + 1000);
  }, [nodes.length]);

  const onConnect = useCallback(
    (connection: Connection) =>
      setEdges((currentEdges) =>
        addEdge({ ...connection, style: { stroke: 'rgba(100,116,139,0.5)' } }, currentEdges),
      ),
    [setEdges],
  );

  /** Adds a new node to the canvas, positioned at the current viewport centre. */
  function addNodeToCanvas(kind: WorkflowNode['kind'], label: string, agentId?: string) {
    const newNodeId = `canvas-${nodeIdCounter.current++}`;
    const canvasPosition = reactFlowInstance
      ? reactFlowInstance.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 })
      : { x: SPINE_X_POSITION, y: nodes.length * NODE_VERTICAL_SPACING };

    const newNode: Node<CanvasNodeData> = {
      id: newNodeId,
      type: kind,
      position: canvasPosition,
      data: { label, kind, agentId: agentId ?? null },
    };
    setNodes((currentNodes) => [...currentNodes, newNode]);
  }

  async function handleSave() {
    if (!workflowName.trim() || !workflowTrigger.trim()) {
      setSaveError('Workflow name and trigger are required.');
      return;
    }
    const steps = extractWorkflowSteps(nodes, edges);
    if (steps.length === 0) {
      setSaveError('Add at least one step before saving.');
      return;
    }
    setIsSaving(true);
    setSaveError(null);
    try {
      await onSave({
        name: workflowName.trim(),
        trigger: workflowTrigger.trim(),
        description: workflowDescription.trim(),
        workerAgentIds: steps.filter((s) => s.kind === 'agent').map((s) => s.agentId!).filter(Boolean),
        steps,
      });
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : 'Save failed. Please try again.');
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-gray-950 flex">
      {/* ── Left panel: metadata form + node palette + actions ──────────── */}
      <div className="w-80 shrink-0 h-full border-r border-gray-800 flex flex-col bg-gray-950">
        <div className="p-5 border-b border-gray-800 flex items-center justify-between">
          <h1 className="text-sm font-semibold text-gray-100">
            {initialWorkflow ? 'Edit Workflow' : 'New Workflow'}
          </h1>
          <button
            type="button"
            onClick={onCancel}
            className="text-xs text-gray-500 hover:text-gray-300 transition-colors"
            aria-label="Close canvas editor"
          >
            ✕ Close
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          <WorkflowMetadataForm
            workflowName={workflowName}
            workflowTrigger={workflowTrigger}
            workflowDescription={workflowDescription}
            onNameChange={setWorkflowName}
            onTriggerChange={setWorkflowTrigger}
            onDescriptionChange={setWorkflowDescription}
          />

          <div className="border-t border-gray-800" />

          <CanvasNodePalette
            availableWorkerAgents={availableAgents.filter((a) => a.kind === 'worker')}
            onAddNode={addNodeToCanvas}
          />

          <div className="text-[11px] text-gray-600 leading-relaxed border border-gray-800 rounded-lg p-3">
            <span className="text-gray-500 font-medium">Tips:</span> Click a step type to add it to the
            canvas. Drag nodes to reorder. Connect nodes by dragging from the dot at the bottom of one
            node to the top of another. Select a node and press Backspace to delete it.
          </div>
        </div>

        {/* Save / cancel footer */}
        <div className="p-5 border-t border-gray-800 space-y-2">
          {saveError && (
            <div className="text-xs text-rose-400 bg-rose-400/10 border border-rose-400/20 rounded-lg px-3 py-2">
              {saveError}
            </div>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving}
              className="flex-1 bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm disabled:opacity-50"
            >
              {isSaving ? 'Saving…' : (initialWorkflow ? 'Save changes' : 'Create workflow')}
            </button>
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2 rounded-lg text-sm text-gray-400 hover:text-gray-200 border border-gray-700 hover:border-gray-600"
            >
              Cancel
            </button>
          </div>
        </div>
      </div>

      {/* ── Right panel: the React Flow interactive canvas ───────────────── */}
      <div className="flex-1 h-full">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          onInit={setReactFlowInstance}
          nodeTypes={CANVAS_NODE_TYPES}
          fitView
          deleteKeyCode="Backspace"
          colorMode="dark"
          defaultEdgeOptions={{
            style: { stroke: 'rgba(100,116,139,0.5)' },
            animated: false,
          }}
        >
          <Background color="rgba(55,65,81,0.4)" gap={24} />
          <Controls />
          <MiniMap
            nodeColor={(node) => MINIMAP_NODE_COLORS[(node.data as CanvasNodeData).kind] ?? '#6b7280'}
            className="bg-gray-900 border border-gray-700 rounded-lg"
          />
        </ReactFlow>
      </div>
    </div>
  );
}

/** Visual workflow editor — a React Flow canvas that lets operators drag, connect, and configure
 *  workflow step nodes rather than filling out a sequential form.
 *
 *  Wraps the inner canvas in a ReactFlowProvider so it owns its own flow state independently
 *  of any other ReactFlow instances on the page. */
export function WorkflowCanvasEditor(props: WorkflowCanvasEditorProps) {
  return (
    <ReactFlowProvider>
      <WorkflowCanvasInner {...props} />
    </ReactFlowProvider>
  );
}
