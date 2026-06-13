// Tests for WorkflowCanvas conversion utilities — verifies that the functions that translate
// between the backend WorkflowGraph schema and React Flow node/edge arrays produce correct output.

import { describe, it, expect } from 'vitest';
import {
  convertWorkflowToCanvasElements,
  buildCanvasFromDraftInput,
  extractWorkflowSteps,
  type CanvasNodeData,
} from './WorkflowCanvas';
import type { WorkflowGraph, WorkflowDraftInput, AgentRecord } from '../../types';
import type { Node, Edge } from '@xyflow/react';

// ── convertWorkflowToCanvasElements ──────────────────────────────────────────

describe('convertWorkflowToCanvasElements', () => {
  it('converts spine nodes to centered canvas positions', () => {
    const graph: WorkflowGraph = {
      nodes: [
        { nodeId: 'n1', label: 'Intake',      kind: 'agent',    lane: 'spine', agentId: 'a1' },
        { nodeId: 'n2', label: 'Validate',    kind: 'function', lane: 'spine', agentId: null },
      ],
      edges: [{ source: 'n1', target: 'n2', label: '' }],
    };
    const [flowNodes, flowEdges] = convertWorkflowToCanvasElements(graph);

    expect(flowNodes).toHaveLength(2);
    expect(flowNodes[0].id).toBe('n1');
    expect(flowNodes[0].type).toBe('agent');
    expect(flowNodes[0].position.y).toBe(0);     // first spine node starts at 0
    expect(flowNodes[1].position.y).toBeGreaterThan(0); // second spine node is below

    expect(flowEdges).toHaveLength(1);
    expect(flowEdges[0].source).toBe('n1');
    expect(flowEdges[0].target).toBe('n2');
  });

  it('filters out gate and terminal nodes', () => {
    const graph: WorkflowGraph = {
      nodes: [
        { nodeId: 'gate1',     label: 'Route',    kind: 'gate',     lane: 'spine', agentId: null },
        { nodeId: 'terminal1', label: 'Complete', kind: 'terminal', lane: 'spine', agentId: null },
        { nodeId: 'agent1',    label: 'Intake',   kind: 'agent',    lane: 'spine', agentId: 'a1' },
      ],
      edges: [],
    };
    const [flowNodes] = convertWorkflowToCanvasElements(graph);
    // Only the agent node should survive — gate and terminal are backend-generated
    expect(flowNodes).toHaveLength(1);
    expect(flowNodes[0].id).toBe('agent1');
  });

  it('positions ready lane nodes to the right of the spine', () => {
    const graph: WorkflowGraph = {
      nodes: [
        { nodeId: 'spine1', label: 'Spine Step', kind: 'agent', lane: 'spine',    agentId: 'a1' },
        { nodeId: 'ready1', label: 'Ready Step', kind: 'agent', lane: 'ready',    agentId: 'a2' },
        { nodeId: 'bad1',   label: 'Not Ready',  kind: 'agent', lane: 'not_ready', agentId: 'a3' },
      ],
      edges: [],
    };
    const [flowNodes] = convertWorkflowToCanvasElements(graph);
    const spineNode    = flowNodes.find((n) => n.id === 'spine1')!;
    const readyNode    = flowNodes.find((n) => n.id === 'ready1')!;
    const notReadyNode = flowNodes.find((n) => n.id === 'bad1')!;

    expect(readyNode.position.x).toBeGreaterThan(spineNode.position.x);
    expect(notReadyNode.position.x).toBeLessThan(spineNode.position.x);
  });
});

// ── buildCanvasFromDraftInput ─────────────────────────────────────────────────

describe('buildCanvasFromDraftInput', () => {
  const agentRegistry: Record<string, AgentRecord> = {
    'agent-intake': {
      agentId: 'agent-intake', name: 'Intake Agent', kind: 'worker',
      description: '', systemPrompt: '', model: '', connectors: [],
      ioContract: { inputs: [], outputs: [] }, rails: {}, isBuiltin: true, createdAt: '',
    },
  };

  it('creates sequential nodes and edges from a steps list', () => {
    const draftInput: WorkflowDraftInput = {
      name: 'Test Workflow', trigger: 'When X', description: '',
      workerAgentIds: [],
      steps: [
        { kind: 'agent',    label: 'Step A', agentId: 'agent-intake' },
        { kind: 'function', label: 'Step B' },
      ],
    };
    const [nodes, edges] = buildCanvasFromDraftInput(draftInput, agentRegistry);

    expect(nodes).toHaveLength(2);
    expect(edges).toHaveLength(1);
    expect(edges[0].source).toBe(nodes[0].id);
    expect(edges[0].target).toBe(nodes[1].id);
  });

  it('falls back to workerAgentIds when steps is empty', () => {
    const draftInput: WorkflowDraftInput = {
      name: 'Test', trigger: 'When Y', description: '',
      workerAgentIds: ['agent-intake'],
    };
    const [nodes] = buildCanvasFromDraftInput(draftInput, agentRegistry);

    expect(nodes).toHaveLength(1);
    const nodeData = nodes[0].data as CanvasNodeData;
    expect(nodeData.label).toBe('Intake Agent'); // resolved from agentRegistry
  });
});

// ── extractWorkflowSteps ──────────────────────────────────────────────────────

describe('extractWorkflowSteps', () => {
  it('produces steps in topological order for a linear chain', () => {
    const nodes: Node[] = [
      { id: 'a', type: 'agent',    position: { x: 0, y: 0   }, data: { label: 'First',  kind: 'agent',    agentId: 'ag1' } },
      { id: 'b', type: 'function', position: { x: 0, y: 140 }, data: { label: 'Second', kind: 'function', agentId: null  } },
      { id: 'c', type: 'agent',    position: { x: 0, y: 280 }, data: { label: 'Third',  kind: 'agent',    agentId: 'ag2' } },
    ];
    const edges: Edge[] = [
      { id: 'e1', source: 'a', target: 'b' },
      { id: 'e2', source: 'b', target: 'c' },
    ];
    const steps = extractWorkflowSteps(nodes, edges);

    expect(steps.map((s) => s.label)).toEqual(['First', 'Second', 'Third']);
  });

  it('sorts disconnected nodes by y-position as a fallback', () => {
    const nodes: Node[] = [
      { id: 'x', type: 'agent', position: { x: 0, y: 200 }, data: { label: 'Lower', kind: 'agent', agentId: null } },
      { id: 'y', type: 'agent', position: { x: 0, y: 50  }, data: { label: 'Upper', kind: 'agent', agentId: null } },
    ];
    const steps = extractWorkflowSteps(nodes, []); // no edges — all disconnected

    expect(steps[0].label).toBe('Upper');
    expect(steps[1].label).toBe('Lower');
  });

  it('preserves agentId on agent steps', () => {
    const nodes: Node[] = [
      { id: 'n', type: 'agent', position: { x: 0, y: 0 }, data: { label: 'Agent', kind: 'agent', agentId: 'my-agent-id' } },
    ];
    const [step] = extractWorkflowSteps(nodes, []);
    expect(step.agentId).toBe('my-agent-id');
  });
});
