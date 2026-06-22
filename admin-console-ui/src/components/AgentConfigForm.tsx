// AgentConfigForm — the generic, schema-driven surface for an agent's behavior-driving config.
//
// Renders whatever the backend declares for an agent (groups of typed, labeled fields) so a new
// agent or a new field appears here with no per-agent UI work (FR-010). Editable fields (the
// validator's/gap questioner's prompts, keyword lists, thresholds, constraint rules) can be changed
// inline — a save persists to the per-agent override and takes effect on the next run (FR-005/014);
// invalid edits surface the backend's message inline and leave prior config intact (FR-006). Each
// field shows default-vs-override provenance with a reset-to-default (FR-007). Read-only fields
// (identity, model, capability rails) are shown but not editable (FR-008).

import { useEffect, useMemo, useState } from 'react';
import { getAgentConfigSchema, saveAgentConfig, resetAgentConfig } from '../api/client';
import type { AgentConfigField, AgentConfigSchema } from '../types';

/** Colored chip showing where a field's value comes from (default vs operator/assistant override). */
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

/** Convert a field's structured value into the raw string an editor binds to. */
function toEditorString(field: AgentConfigField): string {
  switch (field.type) {
    case 'string_list':
      return Array.isArray(field.value) ? (field.value as unknown[]).join(', ') : '';
    case 'rule_list':
    case 'template_list':
      return JSON.stringify(field.value ?? [], null, 2);
    case 'number':
      return field.value == null ? '' : String(field.value);
    default:
      return field.value == null ? '' : String(field.value);
  }
}

/** Parse an editor string back into the structured value to send to the API (throws on bad JSON). */
function fromEditorString(field: AgentConfigField, raw: string): unknown {
  switch (field.type) {
    case 'string_list':
      return raw.split(',').map((item) => item.trim()).filter((item) => item.length > 0);
    case 'rule_list':
    case 'template_list':
      return JSON.parse(raw); // surfaced as an inline error if invalid
    case 'number':
      return Number(raw);
    case 'boolean':
      return raw === 'true';
    default:
      return raw;
  }
}

/** Read-only presentation for non-editable fields (identity, model, capability rails). */
function ReadOnlyValue({ field }: { field: AgentConfigField }) {
  if (field.secret) return <span className="text-gray-400">•••••••• (stored)</span>;
  if (field.type === 'boolean') return <span className="text-gray-300">{field.value ? 'Yes' : 'No'}</span>;
  if (field.type === 'string_list') {
    const items = Array.isArray(field.value) ? (field.value as unknown[]) : [];
    return <span className="text-gray-300">{items.length ? items.map(String).join(', ') : '—'}</span>;
  }
  if (field.type === 'rule_list' || field.type === 'template_list') {
    const items = Array.isArray(field.value) ? (field.value as unknown[]) : [];
    return <span className="text-gray-400">{items.length} item(s)</span>;
  }
  return <p className="text-gray-300 text-xs whitespace-pre-wrap">{String(field.value ?? '') || '—'}</p>;
}

const inputClass =
  'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';

/** The editor control for one editable field, by type. */
function FieldEditor({
  field,
  value,
  onChange,
}: {
  field: AgentConfigField;
  value: string;
  onChange: (next: string) => void;
}) {
  if (field.type === 'enum') {
    return (
      <select className={inputClass} value={value} onChange={(event) => onChange(event.target.value)}>
        {(field.options ?? []).map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  }
  if (field.type === 'boolean') {
    return (
      <select className={inputClass} value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    );
  }
  if (field.type === 'number') {
    return <input type="number" className={inputClass} value={value} onChange={(event) => onChange(event.target.value)} />;
  }
  if (field.type === 'prompt' || field.type === 'textarea' || field.type === 'rule_list' || field.type === 'template_list') {
    const rows = field.type === 'prompt' ? 6 : field.type === 'textarea' ? 3 : 8;
    const mono = field.type === 'rule_list' || field.type === 'template_list';
    return (
      <textarea
        className={`${inputClass} ${mono ? 'font-mono text-xs' : ''}`}
        rows={rows}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }
  // text + string_list (comma-separated) + secret
  return (
    <input
      type={field.secret ? 'password' : 'text'}
      className={inputClass}
      value={value}
      placeholder={field.type === 'string_list' ? 'comma, separated, values' : undefined}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

/**
 * Schema-driven view + editor of an agent's full behavior-driving configuration.
 * Editable fields can be changed and saved; the change is honored on the next run.
 */
export default function AgentConfigForm({
  agentId,
  refreshKey = 0,
}: {
  agentId: string;
  /** Bump to force a re-fetch (e.g. when the assistant changes this agent's config). */
  refreshKey?: number;
}) {
  const [schema, setSchema] = useState<AgentConfigSchema | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);

  const allFields = useMemo(
    () => (schema ? schema.groups.flatMap((group) => group.fields) : []),
    [schema],
  );

  function hydrate(loaded: AgentConfigSchema) {
    setSchema(loaded);
    const initial: Record<string, string> = {};
    for (const group of loaded.groups) {
      for (const field of group.fields) initial[field.key] = toEditorString(field);
    }
    setDrafts(initial);
  }

  useEffect(() => {
    let isActive = true;
    setIsLoading(true);
    setError(null);
    getAgentConfigSchema(agentId)
      .then((result) => {
        if (isActive) hydrate(result);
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
  }, [agentId, refreshKey]);

  const dirtyKeys = useMemo(() => {
    if (!schema) return [] as string[];
    return allFields
      .filter((field) => field.editable && drafts[field.key] !== toEditorString(field))
      .map((field) => field.key);
  }, [allFields, drafts, schema]);

  async function handleSave() {
    setError(null);
    setIsSaving(true);
    try {
      const values: Record<string, unknown> = {};
      for (const key of dirtyKeys) {
        const field = allFields.find((candidate) => candidate.key === key);
        if (!field) continue;
        values[key] = fromEditorString(field, drafts[key]);
      }
      const updated = await saveAgentConfig(agentId, values);
      hydrate(updated);
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Save failed.');
    } finally {
      setIsSaving(false);
    }
  }

  async function handleReset(fieldKeys?: string[]) {
    setError(null);
    setIsSaving(true);
    try {
      hydrate(await resetAgentConfig(agentId, fieldKeys));
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Reset failed.');
    } finally {
      setIsSaving(false);
    }
  }

  if (isLoading) return <p className="text-sm text-gray-500">Loading configuration…</p>;
  if (!schema || !schema.groups.length) {
    return <p className="text-sm text-gray-500">This agent declares no configurable parameters.</p>;
  }

  return (
    <div className="space-y-4">
      <p className="text-[11px] text-gray-500">
        Every behavior-driving setting this agent uses — including criteria previously only in code.
        Changes take effect on the next run. You can also ask the assistant on the right to change any of these.
      </p>
      {error && <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-3 py-2">{error}</p>}

      {schema.groups.map((group) => (
        <div key={group.key} className="rounded-lg border border-gray-800 bg-gray-900/30 p-3">
          <h3 className="text-xs font-semibold text-gray-300 mb-1">{group.label}</h3>
          {group.fields.map((field) => (
            <div key={field.key} className="py-2 border-b border-gray-800/60 last:border-b-0">
              <div className="flex items-center gap-2 mb-1">
                <span className="text-[11px] uppercase tracking-wider text-gray-500">{field.label}</span>
                <SourceBadge source={field.source} />
                {!field.editable && (
                  <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-gray-800 text-gray-500">
                    read-only
                  </span>
                )}
                {field.editable && field.source === 'override' && (
                  <button
                    type="button"
                    onClick={() => handleReset([field.key])}
                    disabled={isSaving}
                    className="text-[10px] text-cyan-400 hover:underline disabled:opacity-50"
                  >
                    reset
                  </button>
                )}
              </div>
              {field.help && <p className="text-[11px] text-gray-600 mb-1">{field.help}</p>}
              {field.editable ? (
                <FieldEditor
                  field={field}
                  value={drafts[field.key] ?? ''}
                  onChange={(next) => setDrafts((prev) => ({ ...prev, [field.key]: next }))}
                />
              ) : (
                <ReadOnlyValue field={field} />
              )}
              {field.workflow_in_effect && (
                <p className="text-[11px] text-amber-300/80 mt-1">
                  In effect for a workflow — edited in the Workflow editor; an agent-level change won't apply there.
                </p>
              )}
            </div>
          ))}
        </div>
      ))}

      <div className="flex items-center gap-2 pt-1">
        <button
          type="button"
          onClick={handleSave}
          disabled={isSaving || dirtyKeys.length === 0}
          className="text-sm px-3 py-1.5 rounded-lg border border-cyan-500/50 text-cyan-200 hover:border-cyan-400 disabled:opacity-40"
        >
          {isSaving ? 'Saving…' : `Save${dirtyKeys.length ? ` (${dirtyKeys.length})` : ''}`}
        </button>
        <button
          type="button"
          onClick={() => handleReset()}
          disabled={isSaving}
          className="text-sm px-3 py-1.5 rounded-lg border border-gray-700 text-gray-300 hover:border-gray-600 disabled:opacity-40"
        >
          Reset all to defaults
        </button>
      </div>
    </div>
  );
}
