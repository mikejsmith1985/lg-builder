// WorkflowEditor — unified pipeline of configurable step cards.
// Every step from Intake through ServiceNow Writeback is visible and configurable here.
// Saving the workflow definition is a single atomic PUT to /api/config/workflow-definition.

import React, { useEffect, useState } from 'react';
import { getAdminConfig, saveWorkflowFullDefinition, saveCustomTemplate } from '../api/client';
import type {
  AdminConsoleConfig,
  WorkflowFullDefinitionPayload,
  WorkflowStepId,
  ServiceNowConfig,
  JiraConfig,
  ValidationConfig,
  WorkflowBlueprintConfig,
} from '../types';
import TemplateGallery from '../components/TemplateGallery';
import { IntakeStepCard } from '../components/step-cards/IntakeStepCard';
import { ValidationStepCard } from '../components/step-cards/ValidationStepCard';
import {
  OPTIONAL_STEP_IDS,
  OPTIONAL_STEP_CATALOG,
  CONNECTOR_LABELS,
  getOptionalStepDescriptor,
  type ConnectorKind,
} from '../config/optionalStepCatalog';
import WorkflowDiagramPreview from './WorkflowDiagramPreview';
import ActionStepBuilder from '../components/ActionStepBuilder';
import GitHubWriteConnectorSection from '../components/GitHubWriteConnectorSection';
import type { ActionStep } from '../types';

// ── Defaults ─────────────────────────────────────────────────────────────────

const DEFAULT_VALIDATION: ValidationConfig = {
  businessValueKeywords: ['business value', 'roi', 'impact', 'revenue', 'cost', 'savings'],
  userPersonaKeywords: ['as a ', 'as an ', 'persona', 'stakeholder'],
  acceptanceCriteriaKeywords: ['acceptance criteria', 'shall', 'must', 'given', 'when', 'then'],
  minWordsForLlm: 20,
  maxGapQuestions: 4,
  dorLlmPrompt: '',
  gapQuestionPrompt: '',
};

const DEFAULT_BLUEPRINT: WorkflowBlueprintConfig = {
  pipelineSteps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
  isNotReadyPathEnabled: true,
  readyPathSteps: ['jira_create', 'servicenow_writeback'],
  notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
  actionSteps: [
    { instanceId: 'jira-create-default', actionKind: 'create', connector: 'jira', config: {} },
    { instanceId: 'servicenow-writeback-default', actionKind: 'writeback', connector: 'servicenow', config: {} },
  ],
};

const DEFAULT_RUNNER = {
  pollIntervalSeconds: 15,
  humanWaitTimeoutSeconds: 0,
  maxAutoResumeAttempts: 0,
  checkpointDirectory: '.hitl_checkpoints',
  environmentLabel: 'development',
};

const DEFAULT_SERVICENOW_CLOSE = {
  jiraDoneStatuses: ['Done'],
  snowCloseState: '7',
  snowCloseCode: 'Solution provided',
  closeComment: 'Work delivered to production — closing per the linked Jira issue.',
};

const EMPTY_DRAFT: WorkflowFullDefinitionPayload = {
  servicenow: null,
  jira: null,
  runner: DEFAULT_RUNNER,
  validation: DEFAULT_VALIDATION,
  blueprint: DEFAULT_BLUEPRINT,
  servicenowClose: DEFAULT_SERVICENOW_CLOSE,
};

/** Project a full admin config (from load or from an applied template) into the editor draft. */
function configToDraft(config: AdminConsoleConfig): WorkflowFullDefinitionPayload {
  return {
    servicenow: config.servicenow ?? null,
    jira: config.jira ?? null,
    runner: config.runner,
    validation: config.validation,
    blueprint: config.workflowBlueprint ?? DEFAULT_BLUEPRINT,
    servicenowClose: config.servicenowClose ?? DEFAULT_SERVICENOW_CLOSE,
  };
}

// OPTIONAL_STEP_IDS now comes from the step catalog (config/optionalStepCatalog) — the
// single source of truth for which optional steps exist, in what order, and how they render.

// ── Blueprint mutation helpers ────────────────────────────────────────────────

function pruneToStep(steps: WorkflowStepId[], pipeline: WorkflowStepId[]): WorkflowStepId[] {
  return steps.filter((s) => pipeline.includes(s));
}

function addStep(draft: WorkflowFullDefinitionPayload, stepId: WorkflowStepId): WorkflowFullDefinitionPayload {
  const existing = draft.blueprint.pipelineSteps.filter((s) => OPTIONAL_STEP_IDS.includes(s));
  if (existing.includes(stepId)) return draft;
  const nextPipeline: WorkflowStepId[] = ['intake', 'validation', ...existing, stepId];
  return {
    ...draft,
    blueprint: {
      ...draft.blueprint,
      pipelineSteps: nextPipeline,
      readyPathSteps: pruneToStep(draft.blueprint.readyPathSteps, nextPipeline),
      notReadyPathSteps: pruneToStep(draft.blueprint.notReadyPathSteps, nextPipeline),
    },
  };
}

function removeStep(draft: WorkflowFullDefinitionPayload, stepId: WorkflowStepId): WorkflowFullDefinitionPayload {
  const nextPipeline = draft.blueprint.pipelineSteps.filter((s) => s !== stepId);
  return {
    ...draft,
    blueprint: {
      ...draft.blueprint,
      pipelineSteps: nextPipeline,
      readyPathSteps: pruneToStep(draft.blueprint.readyPathSteps, nextPipeline),
      notReadyPathSteps: pruneToStep(draft.blueprint.notReadyPathSteps, nextPipeline),
    },
  };
}

function moveStep(
  draft: WorkflowFullDefinitionPayload,
  stepId: WorkflowStepId,
  direction: 'up' | 'down',
): WorkflowFullDefinitionPayload {
  const optional = draft.blueprint.pipelineSteps.filter((s) => OPTIONAL_STEP_IDS.includes(s));
  const idx = optional.indexOf(stepId);
  if (idx < 0) return draft;
  const target = direction === 'up' ? idx - 1 : idx + 1;
  if (target < 0 || target >= optional.length) return draft;
  const reordered = [...optional];
  [reordered[idx], reordered[target]] = [reordered[target], reordered[idx]];
  const nextPipeline: WorkflowStepId[] = ['intake', 'validation', ...reordered];
  return {
    ...draft,
    blueprint: {
      ...draft.blueprint,
      pipelineSteps: nextPipeline,
      readyPathSteps: pruneToStep(draft.blueprint.readyPathSteps, nextPipeline),
      notReadyPathSteps: pruneToStep(draft.blueprint.notReadyPathSteps, nextPipeline),
    },
  };
}

// ── Path config section (read-only preview) ────────────────────────────────

function PathPreviewSection({ blueprint }: { blueprint: WorkflowBlueprintConfig }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="bg-gray-800/40 border border-gray-700 rounded-xl overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-4 py-3 text-left"
      >
        <span className="text-sm font-semibold text-gray-100">Ready &amp; Not-Ready Path Configuration</span>
        <svg
          className={`w-4 h-4 text-gray-400 transform transition-transform ${open ? 'rotate-180' : ''}`}
          fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>
      {open && (
        <div className="border-t border-gray-700 px-4 py-4 space-y-4">
          <WorkflowDiagramPreview config={blueprint} />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs text-gray-400">
            <div>
              <p className="font-medium text-gray-300 mb-1">Ready Path Steps</p>
              <ol className="list-decimal list-inside space-y-0.5">
                {blueprint.readyPathSteps.map((s) => <li key={s}>{s}</li>)}
              </ol>
            </div>
            <div>
              <p className="font-medium text-gray-300 mb-1">Not-Ready Path Steps</p>
              {blueprint.isNotReadyPathEnabled ? (
                <ol className="list-decimal list-inside space-y-0.5">
                  {blueprint.notReadyPathSteps.map((s) => <li key={s}>{s}</li>)}
                </ol>
              ) : (
                <p className="italic text-gray-500">Not-ready path is disabled.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Optional step renderer ────────────────────────────────────────────────────

interface OptionalCardProps {
  stepId: WorkflowStepId;
  draft: WorkflowFullDefinitionPayload;
  setDraft: React.Dispatch<React.SetStateAction<WorkflowFullDefinitionPayload>>;
  optionalSteps: WorkflowStepId[];
  expandedCards: Set<WorkflowStepId>;
  toggleExpand: (id: WorkflowStepId) => void;
  isSaving: boolean;
}

function OptionalStepCard({ stepId, draft, setDraft, optionalSteps, expandedCards, toggleExpand, isSaving }: OptionalCardProps) {
  const idx = optionalSteps.indexOf(stepId);
  const isEnabled = draft.blueprint.pipelineSteps.includes(stepId);
  const canMoveUp = idx > 0;
  const canMoveDown = idx < optionalSteps.length - 1;

  const handleToggle = (enabled: boolean) => {
    setDraft((prev) => enabled ? addStep(prev, stepId) : removeStep(prev, stepId));
  };
  const handleMoveUp = () => setDraft((prev) => moveStep(prev, stepId, 'up'));
  const handleMoveDown = () => setDraft((prev) => moveStep(prev, stepId, 'down'));
  const handleRemove = () => setDraft((prev) => removeStep(prev, stepId));

  const sharedProps = {
    isEnabled, onToggle: handleToggle, canMoveUp, canMoveDown,
    onMoveUp: handleMoveUp, onMoveDown: handleMoveDown, onRemove: handleRemove,
    isExpanded: expandedCards.has(stepId), onToggleExpand: () => toggleExpand(stepId),
  };

  // Card lookup via the catalog — no if/else dispatch. Each descriptor knows how to wire
  // its own (possibly connector-specific) props.
  const descriptor = getOptionalStepDescriptor(stepId);
  if (!descriptor) return null;
  return <>{descriptor.render({ sharedProps, draft, setDraft, isSaving })}</>;
}

// ── Save-as-template inline form ──────────────────────────────────────────────

function SaveAsTemplateForm({ onSaved }: { onSaved: () => void }) {
  const [isOpen, setIsOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [icon, setIcon] = useState('📋');
  const [isSaving, setIsSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');

  const handleSave = async () => {
    if (!name.trim()) { setError('Name is required.'); return; }
    setIsSaving(true);
    setError('');
    try {
      await saveCustomTemplate(name.trim(), description.trim(), icon);
      setName(''); setDescription(''); setIcon('📋');
      setIsOpen(false);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
      // Tell the page to refresh the Template Gallery so the new template shows immediately
      // (the gallery loads its list on mount and won't otherwise know a template was added).
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save template.');
    } finally {
      setIsSaving(false);
    }
  };

  if (!isOpen) {
    return (
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => setIsOpen(true)}
          className="text-xs px-3 py-1.5 border border-dashed border-gray-600 text-gray-400 rounded-lg hover:border-cyan-500/50 hover:text-cyan-400 transition-colors"
        >
          + Save as template
        </button>
        {saved && <span className="text-xs text-emerald-400">✓ Template saved</span>}
      </div>
    );
  }

  return (
    <div className="bg-gray-800/60 border border-gray-700 rounded-xl p-4 space-y-3">
      <p className="text-xs font-semibold text-gray-300">Save this configuration as a reusable template</p>
      <div className="flex gap-2">
        <input type="text" value={icon} onChange={(e) => setIcon(e.target.value)}
          placeholder="📋" maxLength={4}
          className="w-12 text-center px-2 py-1.5 rounded-lg text-sm bg-gray-900 border border-gray-700 text-gray-100 focus:outline-none focus:border-cyan-500" />
        <input type="text" value={name} onChange={(e) => setName(e.target.value)}
          placeholder="Template name (required)" maxLength={80}
          className="flex-1 px-3 py-1.5 rounded-lg text-sm bg-gray-900 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500" />
      </div>
      <input type="text" value={description} onChange={(e) => setDescription(e.target.value)}
        placeholder="Short description (optional)" maxLength={300}
        className="w-full px-3 py-1.5 rounded-lg text-sm bg-gray-900 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500" />
      {error && <p className="text-xs text-rose-400">{error}</p>}
      <div className="flex gap-2">
        <button type="button" onClick={() => void handleSave()} disabled={isSaving || !name.trim()}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 transition-colors">
          {isSaving ? 'Saving…' : 'Save template'}
        </button>
        <button type="button" onClick={() => { setIsOpen(false); setError(''); }}
          className="px-3 py-1.5 rounded-lg text-xs text-gray-400 hover:text-gray-200 transition-colors">
          Cancel
        </button>
      </div>
    </div>
  );
}

// ── Save status bar ────────────────────────────────────────────────────────────

function SaveBar({
  isSaving, saveStatus, saveErrorMessage, onSave, onTemplateSaved,
}: {
  isSaving: boolean;
  saveStatus: 'idle' | 'saved' | 'error';
  saveErrorMessage: string | null;
  onSave: () => void;
  onTemplateSaved: () => void;
}) {
  return (
    <div className="space-y-3 pt-2">
      <div className="flex items-center gap-4">
        <button
          type="button" onClick={onSave} disabled={isSaving}
          className="px-5 py-2 rounded-lg text-sm font-semibold transition-all duration-150
            bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isSaving ? 'Saving…' : 'Save Workflow Definition'}
        </button>
        {saveStatus === 'saved' && (
          <span className="text-sm text-emerald-400">✓ Saved — takes effect on the next workflow run</span>
        )}
        {saveStatus === 'error' && saveErrorMessage && (
          <span className="text-sm text-rose-400">{saveErrorMessage}</span>
        )}
      </div>
      <SaveAsTemplateForm onSaved={onTemplateSaved} />
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function WorkflowEditor() {
  const [draft, setDraft] = useState<WorkflowFullDefinitionPayload>(EMPTY_DRAFT);
  const [expandedCards, setExpandedCards] = useState<Set<WorkflowStepId>>(new Set(['intake']));
  const [isSaving, setIsSaving] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saved' | 'error'>('idle');
  const [saveErrorMessage, setSaveErrorMessage] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  // Bumped after saving a custom template so the Template Gallery reloads its list.
  const [galleryRefreshKey, setGalleryRefreshKey] = useState(0);

  useEffect(() => {
    (async () => {
      setIsLoading(true);
      setLoadError(null);
      try {
        const cfg = await getAdminConfig();
        setDraft(configToDraft(cfg));
      } catch {
        setLoadError('Failed to load workflow configuration. Using defaults.');
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const toggleExpand = (id: WorkflowStepId) => {
    setExpandedCards((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  };

  const handleSave = async () => {
    setIsSaving(true);
    setSaveStatus('idle');
    setSaveErrorMessage(null);
    try {
      await saveWorkflowFullDefinition(draft);
      setSaveStatus('saved');
      setTimeout(() => setSaveStatus('idle'), 3500);
    } catch (err) {
      setSaveStatus('error');
      setSaveErrorMessage(err instanceof Error ? err.message : 'Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  // All optional steps in order (whether enabled or not), derived from catalog order
  const optionalSteps = OPTIONAL_STEP_IDS.filter((id) =>
    draft.blueprint.pipelineSteps.includes(id)
  );
  // Steps in pipeline that aren't yet included (for future "Add Step" UX)
  const activeOptional = OPTIONAL_STEP_IDS.filter((id) =>
    draft.blueprint.pipelineSteps.includes(id)
  );

  return (
    <div className="space-y-4 max-w-3xl">
      {/* Page header */}
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">Workflow Editor</h1>
        <p className="text-sm text-gray-400 mt-1">
          Configure every step of your intake pipeline — Intake, Validation, and optional steps — then save as a single definition.
        </p>
      </div>

      {/* Template Gallery — one-click starting points. Applying a template refreshes the
          draft below; "Start from scratch" resets it to the empty default. */}
      <TemplateGallery
        refreshSignal={galleryRefreshKey}
        onTemplateApplied={(config) => {
          setDraft(configToDraft(config));
          setSaveStatus('idle');
        }}
        onStartFromScratch={() => {
          setDraft(EMPTY_DRAFT);
          setSaveStatus('idle');
        }}
      />

      {loadError && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {loadError}
        </div>
      )}

      {isLoading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-14 bg-gray-800/40 border border-gray-700 rounded-xl animate-pulse" />
          ))}
        </div>
      ) : (
        <div className="space-y-3">
          {/* Locked steps */}
          <IntakeStepCard
            servicenow={draft.servicenow ?? undefined}
            onChange={(cfg: ServiceNowConfig) => setDraft((prev) => ({ ...prev, servicenow: cfg }))}
            isExpanded={expandedCards.has('intake')}
            onToggleExpand={() => toggleExpand('intake')}
            isSaving={isSaving}
          />

          <ValidationStepCard
            validation={draft.validation}
            onChange={(cfg: ValidationConfig) => setDraft((prev) => ({ ...prev, validation: cfg }))}
            isExpanded={expandedCards.has('validation')}
            onToggleExpand={() => toggleExpand('validation')}
            isSaving={isSaving}
          />

          {/* Optional steps in pipeline order */}
          {activeOptional.map((stepId) => (
            <OptionalStepCard
              key={stepId}
              stepId={stepId}
              draft={draft}
              setDraft={setDraft}
              optionalSteps={optionalSteps}
              expandedCards={expandedCards}
              toggleExpand={toggleExpand}
              isSaving={isSaving}
            />
          ))}

          {/* Add optional steps that aren't in the pipeline yet — grouped by the system
              (connector) they act on, with friendly labels, so non-technical authors can
              see at a glance what each step talks to. */}
          {OPTIONAL_STEP_CATALOG.some((d) => !draft.blueprint.pipelineSteps.includes(d.stepId)) && (
            <div className="space-y-2 pt-1">
              <p className="text-xs text-gray-500">Add optional steps:</p>
              {(['servicenow', 'jira', 'internal'] as ConnectorKind[]).map((connector) => {
                const available = OPTIONAL_STEP_CATALOG.filter(
                  (d) => d.connectorKind === connector && !draft.blueprint.pipelineSteps.includes(d.stepId),
                );
                if (available.length === 0) return null;
                return (
                  <div key={connector} className="flex flex-wrap items-center gap-2">
                    <span className="text-[10px] uppercase tracking-wide text-gray-500 w-20 shrink-0">
                      {CONNECTOR_LABELS[connector]}
                    </span>
                    {available.map((d) => (
                      <button
                        key={d.stepId} type="button"
                        onClick={() => setDraft((prev) => addStep(prev, d.stepId))}
                        disabled={isSaving}
                        className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-50 transition-colors"
                      >
                        + {d.label}
                      </button>
                    ))}
                  </div>
                );
              })}
            </div>
          )}

          {/* Composable ready-path actions — the heart of the builder. Repeatable, reorderable
              Create/Writeback/Close actions bound to connectors, run in order after validation. */}
          <ActionStepBuilder
            actionSteps={draft.blueprint.actionSteps ?? []}
            isSaving={isSaving}
            onChange={(nextActionSteps: ActionStep[]) =>
              setDraft((prev) => ({
                ...prev,
                blueprint: { ...prev.blueprint, actionSteps: nextActionSteps },
              }))
            }
          />

          {/* GitHub write-connector connection — needed for any Create/Writeback/Close → GitHub action. */}
          <GitHubWriteConnectorSection />

          {/* Save bar */}
          <SaveBar
            isSaving={isSaving} saveStatus={saveStatus}
            saveErrorMessage={saveErrorMessage} onSave={handleSave}
            onTemplateSaved={() => setGalleryRefreshKey((k) => k + 1)}
          />

          {/* Path routing preview */}
          <PathPreviewSection blueprint={draft.blueprint} />
        </div>
      )}
    </div>
  );
}
