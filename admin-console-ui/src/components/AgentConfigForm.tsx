// AgentConfigForm — the generic, schema-driven surface for an agent's behavior-driving config.
//
// Renders whatever the backend declares for an agent (groups of typed, labeled fields) so a new
// agent or a new field appears here with no per-agent UI work (FR-010). This file is the US1
// READ-ONLY surface: every behavior-driving parameter — including the DoR validator's previously
// hidden constraint rules and keyword lists — is shown as a labeled control with its
// default/override provenance and read-only state made explicit (FR-001/002/004, SC-007).
// Editing arrives in US2; the same schema then drives the editors.

import { useEffect, useState } from 'react';
import { getAgentConfigSchema } from '../api/client';
import type { AgentConfigField, AgentConfigSchema } from '../types';

/** Small colored chip showing where a field's value comes from (default vs operator override). */
function SourceBadge({ source }: { source: AgentConfigField['source'] }) {
  const styles: Record<string, string> = {
    default: 'bg-gray-700/40 text-gray-400',
    global: 'bg-amber-500/15 text-amber-300',
    override: 'bg-cyan-500/15 text-cyan-300',
  };
  const label = source === 'override' ? 'overridden' : source;
  return (
    <span className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded ${styles[source] ?? styles.default}`}>
      {label}
    </span>
  );
}

/** Render a single field's value read-only, choosing a presentation by its declared type. */
function FieldValue({ field }: { field: AgentConfigField }) {
  if (field.secret) {
    return <span className="text-gray-400">•••••••• (stored)</span>;
  }
  const value = field.value;
  switch (field.type) {
    case 'boolean':
      return <span className="text-gray-300">{value ? 'Yes' : 'No'}</span>;
    case 'string_list': {
      const items = Array.isArray(value) ? (value as unknown[]) : [];
      return items.length ? (
        <div className="flex flex-wrap gap-1">
          {items.map((item, index) => (
            <span key={index} className="text-[11px] px-1.5 py-0.5 rounded bg-gray-800 border border-gray-700 text-gray-300">
              {String(item)}
            </span>
          ))}
        </div>
      ) : (
        <span className="text-gray-500">—</span>
      );
    }
    case 'rule_list': {
      const rules = Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
      return (
        <ul className="space-y-1.5">
          {rules.map((rule, index) => (
            <li key={index} className="rounded-lg bg-gray-950/40 border border-gray-800 px-3 py-2">
              <p className="text-gray-200 text-xs font-medium">{String(rule['rule_name'] ?? `Rule ${index + 1}`)}</p>
              <p className="text-gray-500 text-[11px] mt-0.5">{String(rule['missing_reason'] ?? '')}</p>
            </li>
          ))}
          {!rules.length && <li className="text-gray-500">—</li>}
        </ul>
      );
    }
    case 'template_list': {
      const templates = Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
      return (
        <ul className="space-y-1.5">
          {templates.map((template, index) => (
            <li key={index} className="rounded-lg bg-gray-950/40 border border-gray-800 px-3 py-2">
              <p className="text-gray-200 text-xs font-medium">{String(template['criterion_name'] ?? `Template ${index + 1}`)}</p>
              <p className="text-gray-400 text-[11px] mt-0.5">{String(template['question_text'] ?? '')}</p>
            </li>
          ))}
          {!templates.length && <li className="text-gray-500">—</li>}
        </ul>
      );
    }
    case 'prompt':
    case 'textarea':
      return <p className="text-gray-300 text-xs whitespace-pre-wrap">{String(value ?? '') || '—'}</p>;
    default:
      return <span className="text-gray-300">{String(value ?? '') || '—'}</span>;
  }
}

/** One labeled field row: label + provenance/read-only badges, help, value, and workflow shadow. */
function FieldRow({ field }: { field: AgentConfigField }) {
  return (
    <div className="py-2 border-b border-gray-800/60 last:border-b-0">
      <div className="flex items-center gap-2 mb-1">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">{field.label}</span>
        <SourceBadge source={field.source} />
        {!field.editable && (
          <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-gray-800 text-gray-500">
            read-only
          </span>
        )}
      </div>
      {field.help && <p className="text-[11px] text-gray-600 mb-1">{field.help}</p>}
      <FieldValue field={field} />
      {field.workflow_in_effect && (
        <p className="text-[11px] text-amber-300/80 mt-1">
          In effect for a workflow — edited in the Workflow editor; an agent-level change won't apply there.
        </p>
      )}
    </div>
  );
}

/**
 * Read-only, schema-driven view of an agent's full behavior-driving configuration.
 * Fetches the declared schema for `agentId` and renders every group/field.
 */
export default function AgentConfigForm({ agentId }: { agentId: string }) {
  const [schema, setSchema] = useState<AgentConfigSchema | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    let isActive = true;
    setIsLoading(true);
    setError(null);
    getAgentConfigSchema(agentId)
      .then((result) => {
        if (isActive) setSchema(result);
      })
      .catch((caught: unknown) => {
        if (isActive) setError(caught instanceof Error ? caught.message : 'Failed to load configuration.');
      })
      .finally(() => {
        if (isActive) setIsLoading(false);
      });
    return () => {
      isActive = false;
    };
  }, [agentId]);

  if (isLoading) return <p className="text-sm text-gray-500">Loading configuration…</p>;
  if (error) return <p className="text-sm text-rose-300">{error}</p>;
  if (!schema || !schema.groups.length) {
    return <p className="text-sm text-gray-500">This agent declares no configurable parameters.</p>;
  }

  return (
    <div className="space-y-4">
      <p className="text-[11px] text-gray-500">
        Every behavior-driving setting this agent uses — including criteria previously only in code.
        You can also ask the assistant on the right to change any of these.
      </p>
      {schema.groups.map((group) => (
        <div key={group.key} className="rounded-lg border border-gray-800 bg-gray-900/30 p-3">
          <h3 className="text-xs font-semibold text-gray-300 mb-1">{group.label}</h3>
          {group.fields.map((field) => (
            <FieldRow key={field.key} field={field} />
          ))}
        </div>
      ))}
    </div>
  );
}
