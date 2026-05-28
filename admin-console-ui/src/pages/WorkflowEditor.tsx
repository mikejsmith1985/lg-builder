// WorkflowEditor — configure AI validation rules and keyword lists for ticket analysis.
// Replaced the old free-text textarea approach with structured keyword tag editors
// and numeric threshold fields that directly map to the validation engine config.

import React, { useEffect, useState } from 'react';
import {
  getAdminConfig,
  saveValidationConfig,
  getWorkflows,
  createWorkflow,
  deleteWorkflow,
  saveWorkflowBlueprintConfig,
} from '../api/client';
import type { ValidationConfig, Workflow, WorkflowBlueprintConfig, WorkflowStepId } from '../types';
import TabBar from '../components/TabBar';
import TagListEditor from '../components/TagListEditor';

// ── Constants ───────────────────────────────────────────────────────────────

const EDITOR_TABS = [
  { id: 'validation', label: 'Validation Rules' },
  { id: 'workflow-builder', label: 'Workflow Builder' },
  { id: 'gap-analysis', label: 'Gap Analysis Templates' },
] as const;

type EditorTabId = (typeof EDITOR_TABS)[number]['id'];

const DEFAULT_VALIDATION_CONFIG: ValidationConfig = {
  businessValueKeywords: ['business value', 'roi', 'impact', 'revenue', 'cost', 'savings'],
  userPersonaKeywords: ['as a ', 'as an ', 'persona', 'stakeholder'],
  acceptanceCriteriaKeywords: ['acceptance criteria', 'shall', 'must', 'given', 'when', 'then'],
  minWordsForLlm: 20,
  maxGapQuestions: 4,
};

const WORKFLOW_STEP_CATALOG: ReadonlyArray<{ id: WorkflowStepId; label: string }> = [
  { id: 'intake', label: 'Intake' },
  { id: 'validation', label: 'Validation' },
  { id: 'gap_analysis', label: 'Gap Analysis' },
  { id: 'hitl_pause', label: 'HITL Pause' },
  { id: 'jira_create', label: 'Jira Create' },
  { id: 'servicenow_writeback', label: 'ServiceNow Writeback' },
];

const OPTIONAL_PIPELINE_STEP_IDS: WorkflowStepId[] = [
  'gap_analysis',
  'hitl_pause',
  'jira_create',
  'servicenow_writeback',
];

const DEFAULT_WORKFLOW_BLUEPRINT: WorkflowBlueprintConfig = {
  pipelineSteps: [
    'intake',
    'validation',
    'gap_analysis',
    'hitl_pause',
    'jira_create',
    'servicenow_writeback',
  ],
  isNotReadyPathEnabled: true,
  readyPathSteps: ['jira_create', 'servicenow_writeback'],
  notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
};

const MIN_WORDS_LOWER_BOUND = 5;
const MAX_WORDS_UPPER_BOUND = 500;
const MAX_GAP_QUESTIONS_LOWER_BOUND = 1;
const MAX_GAP_QUESTIONS_UPPER_BOUND = 10;

// ── Validation Rules tab ────────────────────────────────────────────────────

interface ValidationTabProps {
  initialConfig: ValidationConfig;
  isSaving: boolean;
  onSave: (config: ValidationConfig) => Promise<void>;
}

/**
 * ValidationTab — structured keyword editors and threshold settings that directly
 * control which tickets the AI considers well-formed enough to process.
 */
function ValidationTab({ initialConfig, isSaving, onSave }: ValidationTabProps) {
  const [formValues, setFormValues] = useState<ValidationConfig>(initialConfig);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setFormValues(initialConfig);
  }, [initialConfig]);

  const handleKeywordsChange = (field: keyof Pick<
    ValidationConfig,
    'businessValueKeywords' | 'userPersonaKeywords' | 'acceptanceCriteriaKeywords'
  >, updatedKeywords: string[]) => {
    setFormValues((previous) => ({ ...previous, [field]: updatedKeywords }));
    setSaveSuccessMessage(null);
  };

  const handleThresholdChange = (
    field: 'minWordsForLlm' | 'maxGapQuestions',
    rawValue: string
  ) => {
    const parsedValue = parseInt(rawValue, 10);
    if (!isNaN(parsedValue)) {
      setFormValues((previous) => ({ ...previous, [field]: parsedValue }));
      setSaveSuccessMessage(null);
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('Validation rules saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-8 max-w-3xl">
      <p className="text-sm text-gray-600">
        These keyword lists tell the AI which phrases indicate a complete, well-structured ticket.
        Tickets that are missing keywords from these categories will trigger gap questions.
      </p>

      {/* Keyword Lists section */}
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-5">
          Keyword Lists
        </h3>
        <div className="space-y-6">
          <div>
            <label className="block text-sm font-medium text-gray-800 mb-1">
              Business Value Keywords
            </label>
            <p className="text-xs text-gray-500 mb-2">
              At least one of these phrases must appear to confirm the ticket explains its business value
            </p>
            <TagListEditor
              tags={formValues.businessValueKeywords}
              onChange={(updatedKeywords) => handleKeywordsChange('businessValueKeywords', updatedKeywords)}
              placeholder="Add keyword..."
              inputLabel="Business value keyword"
              isDisabled={isSaving}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-800 mb-1">
              User Persona Keywords
            </label>
            <p className="text-xs text-gray-500 mb-2">
              Phrases indicating the ticket describes who the feature is for (e.g. "as a manager")
            </p>
            <TagListEditor
              tags={formValues.userPersonaKeywords}
              onChange={(updatedKeywords) => handleKeywordsChange('userPersonaKeywords', updatedKeywords)}
              placeholder="Add keyword..."
              inputLabel="User persona keyword"
              isDisabled={isSaving}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-800 mb-1">
              Acceptance Criteria Keywords
            </label>
            <p className="text-xs text-gray-500 mb-2">
              Phrases indicating the ticket contains testable acceptance criteria
            </p>
            <TagListEditor
              tags={formValues.acceptanceCriteriaKeywords}
              onChange={(updatedKeywords) => handleKeywordsChange('acceptanceCriteriaKeywords', updatedKeywords)}
              placeholder="Add keyword..."
              inputLabel="Acceptance criteria keyword"
              isDisabled={isSaving}
            />
          </div>
        </div>
      </section>

      {/* Thresholds section */}
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-5">
          Thresholds
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <label htmlFor="min-words-llm" className="block text-sm font-medium text-gray-700 mb-1">
              Minimum Words Before AI Validation
            </label>
            <input
              id="min-words-llm"
              type="number"
              min={MIN_WORDS_LOWER_BOUND}
              max={MAX_WORDS_UPPER_BOUND}
              value={formValues.minWordsForLlm}
              onChange={(e) => handleThresholdChange('minWordsForLlm', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">
              Tickets shorter than this word count are rejected before reaching the AI (saves cost)
            </p>
          </div>

          <div>
            <label htmlFor="max-gap-questions" className="block text-sm font-medium text-gray-700 mb-1">
              Max Gap Questions Per Ticket
            </label>
            <input
              id="max-gap-questions"
              type="number"
              min={MAX_GAP_QUESTIONS_LOWER_BOUND}
              max={MAX_GAP_QUESTIONS_UPPER_BOUND}
              value={formValues.maxGapQuestions}
              onChange={(e) => handleThresholdChange('maxGapQuestions', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">
              Maximum number of clarifying questions the AI will ask per ticket before escalating
            </p>
          </div>
        </div>
      </section>

      <div className="flex items-center gap-4 pt-2">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Rules'}
        </button>
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-green-700">✓ {saveSuccessMessage}</span>
        )}
      </div>
    </form>
  );
}

function getStepLabel(stepId: WorkflowStepId): string {
  const stepDefinition = WORKFLOW_STEP_CATALOG.find((candidateStep) => candidateStep.id === stepId);
  return stepDefinition?.label ?? stepId;
}

interface WorkflowBuilderTabProps {
  initialConfig: WorkflowBlueprintConfig;
  isSaving: boolean;
  onSave: (config: WorkflowBlueprintConfig) => Promise<void>;
  saveMessage: string | null;
  saveErrorMessage: string | null;
}

function WorkflowBuilderTab({
  initialConfig,
  isSaving,
  onSave,
  saveMessage,
  saveErrorMessage,
}: WorkflowBuilderTabProps) {
  const [draftConfig, setDraftConfig] = useState<WorkflowBlueprintConfig>(initialConfig);

  const prunePathStepsToPipeline = (
    pathSteps: WorkflowStepId[],
    pipelineSteps: WorkflowStepId[],
  ): WorkflowStepId[] => pathSteps.filter((stepId) => pipelineSteps.includes(stepId));

  const chooseDefaultPathStep = (pipelineSteps: WorkflowStepId[]): WorkflowStepId | null => {
    if (pipelineSteps.includes('jira_create')) {
      return 'jira_create';
    }
    return pipelineSteps[0] ?? null;
  };

  useEffect(() => {
    setDraftConfig(initialConfig);
  }, [initialConfig]);

  const selectedOptionalSteps = draftConfig.pipelineSteps.filter((stepId) =>
    OPTIONAL_PIPELINE_STEP_IDS.includes(stepId),
  );

  const togglePipelineStep = (stepId: WorkflowStepId, isEnabled: boolean) => {
    setDraftConfig((previousConfig) => {
      const lockedSteps: WorkflowStepId[] = ['intake', 'validation'];
      const existingOptionalSteps = previousConfig.pipelineSteps.filter((candidateStepId) =>
        OPTIONAL_PIPELINE_STEP_IDS.includes(candidateStepId),
      );
      const nextOptionalSteps = isEnabled
        ? existingOptionalSteps.includes(stepId)
          ? existingOptionalSteps
          : [...existingOptionalSteps, stepId]
        : existingOptionalSteps.filter((candidateStepId) => candidateStepId !== stepId);
      const nextPipelineSteps: WorkflowStepId[] = [...lockedSteps, ...nextOptionalSteps];
      return {
        ...previousConfig,
        pipelineSteps: nextPipelineSteps,
        readyPathSteps: prunePathStepsToPipeline(previousConfig.readyPathSteps, nextPipelineSteps),
        notReadyPathSteps: prunePathStepsToPipeline(previousConfig.notReadyPathSteps, nextPipelineSteps),
      };
    });
  };

  const moveOptionalPipelineStep = (stepId: WorkflowStepId, direction: 'up' | 'down') => {
    setDraftConfig((previousConfig) => {
      const lockedSteps: WorkflowStepId[] = ['intake', 'validation'];
      const existingOptionalSteps = previousConfig.pipelineSteps.filter((candidateStepId) =>
        OPTIONAL_PIPELINE_STEP_IDS.includes(candidateStepId),
      );
      const stepIndex = existingOptionalSteps.indexOf(stepId);
      if (stepIndex < 0) {
        return previousConfig;
      }
      const targetIndex = direction === 'up' ? stepIndex - 1 : stepIndex + 1;
      if (targetIndex < 0 || targetIndex >= existingOptionalSteps.length) {
        return previousConfig;
      }
      const reorderedSteps = [...existingOptionalSteps];
      [reorderedSteps[stepIndex], reorderedSteps[targetIndex]] = [reorderedSteps[targetIndex], reorderedSteps[stepIndex]];
      const nextPipelineSteps: WorkflowStepId[] = [...lockedSteps, ...reorderedSteps];
      return {
        ...previousConfig,
        pipelineSteps: nextPipelineSteps,
        readyPathSteps: prunePathStepsToPipeline(previousConfig.readyPathSteps, nextPipelineSteps),
        notReadyPathSteps: prunePathStepsToPipeline(previousConfig.notReadyPathSteps, nextPipelineSteps),
      };
    });
  };

  const updatePathStep = (
    pathName: 'readyPathSteps' | 'notReadyPathSteps',
    stepIndex: number,
    stepId: WorkflowStepId,
  ) => {
    setDraftConfig((previousConfig) => {
      const nextPathSteps = [...previousConfig[pathName]];
      nextPathSteps[stepIndex] = stepId;
      return { ...previousConfig, [pathName]: nextPathSteps };
    });
  };

  const addPathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps') => {
    setDraftConfig((previousConfig) => {
      const defaultStepId = chooseDefaultPathStep(previousConfig.pipelineSteps);
      if (!defaultStepId) {
        return previousConfig;
      }
      return {
        ...previousConfig,
        [pathName]: [...previousConfig[pathName], defaultStepId],
      };
    });
  };

  const removePathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps', stepIndex: number) => {
    setDraftConfig((previousConfig) => ({
      ...previousConfig,
      [pathName]: previousConfig[pathName].filter((_, currentIndex) => currentIndex !== stepIndex),
    }));
  };

  const movePathStep = (
    pathName: 'readyPathSteps' | 'notReadyPathSteps',
    stepIndex: number,
    direction: 'up' | 'down',
  ) => {
    setDraftConfig((previousConfig) => {
      const nextPathSteps = [...previousConfig[pathName]];
      const targetIndex = direction === 'up' ? stepIndex - 1 : stepIndex + 1;
      if (targetIndex < 0 || targetIndex >= nextPathSteps.length) {
        return previousConfig;
      }
      [nextPathSteps[stepIndex], nextPathSteps[targetIndex]] = [nextPathSteps[targetIndex], nextPathSteps[stepIndex]];
      return { ...previousConfig, [pathName]: nextPathSteps };
    });
  };

  const pipelineStepOptions = draftConfig.pipelineSteps;
  const canAddReadyPathStep = chooseDefaultPathStep(draftConfig.pipelineSteps) !== null;
  const canAddNotReadyPathStep = chooseDefaultPathStep(draftConfig.pipelineSteps) !== null;

  return (
    <div className="space-y-8 max-w-4xl">
      <section className="bg-blue-50 border border-blue-200 rounded-lg p-5 space-y-3">
        <h3 className="text-base font-semibold text-blue-900">Workflow Builder Guide</h3>
        <p className="text-sm text-blue-900">
          This page controls what happens after Intake and Validation. Use it to choose which approved
          steps are available, then define the exact step order for the <strong>Ready</strong> and
          <strong> Not Ready</strong> paths.
        </p>
        <ol className="space-y-2 text-sm text-blue-900 list-decimal list-inside">
          <li>Turn optional steps on or off in <strong>Pipeline Steps</strong>.</li>
          <li>Use <strong>Up/Down</strong> to set the execution order.</li>
          <li>Set the step sequence for <strong>Ready Path</strong> when a ticket is complete.</li>
          <li>
            Set the step sequence for <strong>Not Ready Path</strong> when details are missing and human
            follow-up is needed.
          </li>
        </ol>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border border-green-200 bg-green-50 rounded-lg p-4">
          <h4 className="text-sm font-semibold text-green-900 mb-2">Ready Path (complete ticket)</h4>
          <p className="text-sm text-green-900">
            Use this path for tickets that pass review and should move into engineering execution.
          </p>
        </div>
        <div className="border border-amber-200 bg-amber-50 rounded-lg p-4">
          <h4 className="text-sm font-semibold text-amber-900 mb-2">Not Ready Path (needs clarification)</h4>
          <p className="text-sm text-amber-900">
            Use this path to ask questions, pause for Product Owner input, and resume once gaps are resolved.
          </p>
        </div>
      </section>

      <section className="bg-gray-50 border border-gray-200 rounded-lg p-4">
        <h4 className="text-sm font-semibold text-gray-900 mb-2">Save-time guardrails</h4>
        <ul className="text-sm text-gray-700 space-y-1 list-disc list-inside">
          <li>Intake and Validation stay first and cannot be removed.</li>
          <li>Ready path must include Jira Create before ServiceNow Writeback.</li>
          <li>If enabled, Not Ready path must include Gap Analysis and end at HITL Pause.</li>
        </ul>
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide">Pipeline Steps</h3>
        <div className="bg-gray-50 border border-gray-200 rounded-md p-4 space-y-3">
          <div className="text-sm text-gray-700">Locked steps: Intake → Validation</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {OPTIONAL_PIPELINE_STEP_IDS.map((stepId) => {
              const isEnabled = selectedOptionalSteps.includes(stepId);
              return (
                <label key={stepId} className="flex items-center gap-2 text-sm text-gray-800">
                  <input
                    type="checkbox"
                    checked={isEnabled}
                    onChange={(event) => togglePipelineStep(stepId, event.target.checked)}
                    disabled={isSaving}
                  />
                  {getStepLabel(stepId)}
                </label>
              );
            })}
          </div>
          <div className="space-y-2">
            {selectedOptionalSteps.map((stepId, index) => (
              <div key={stepId} className="flex items-center justify-between border border-gray-200 rounded-md px-3 py-2 bg-white">
                <span className="text-sm text-gray-800">{getStepLabel(stepId)}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => moveOptionalPipelineStep(stepId, 'up')}
                    disabled={isSaving || index === 0}
                    className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
                  >
                    Up
                  </button>
                  <button
                    type="button"
                    onClick={() => moveOptionalPipelineStep(stepId, 'down')}
                    disabled={isSaving || index === selectedOptionalSteps.length - 1}
                    className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
                  >
                    Down
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide">Ready Path Steps</h3>
        <div className="space-y-2">
          {draftConfig.readyPathSteps.map((stepId, index) => (
            <div key={`ready-step-${index}`} className="flex items-center gap-2">
              <select
                value={stepId}
                onChange={(event) =>
                  updatePathStep('readyPathSteps', index, event.target.value as WorkflowStepId)
                }
                disabled={isSaving}
                className="px-3 py-2 border border-gray-300 rounded-md text-sm"
              >
                {pipelineStepOptions.map((pipelineStepId) => (
                  <option key={`ready-option-${pipelineStepId}`} value={pipelineStepId}>
                    {getStepLabel(pipelineStepId)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => movePathStep('readyPathSteps', index, 'up')}
                disabled={isSaving || index === 0}
                className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
              >
                Up
              </button>
              <button
                type="button"
                onClick={() => movePathStep('readyPathSteps', index, 'down')}
                disabled={isSaving || index === draftConfig.readyPathSteps.length - 1}
                className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
              >
                Down
              </button>
              <button
                type="button"
                onClick={() => removePathStep('readyPathSteps', index)}
                disabled={isSaving || draftConfig.readyPathSteps.length <= 1}
                className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
              >
                Remove
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => addPathStep('readyPathSteps')}
            disabled={isSaving || !canAddReadyPathStep}
            className="text-xs px-3 py-1 border rounded-md"
          >
            Add Ready Path Step
          </button>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex items-center gap-3">
          <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide">Not Ready Path Steps</h3>
          <label className="flex items-center gap-2 text-sm text-gray-700">
            <input
              type="checkbox"
              checked={draftConfig.isNotReadyPathEnabled}
              onChange={(event) =>
                setDraftConfig((previousConfig) => ({
                  ...previousConfig,
                  isNotReadyPathEnabled: event.target.checked,
                  notReadyPathSteps: event.target.checked ? previousConfig.notReadyPathSteps : [],
                }))
              }
              disabled={isSaving}
            />
            Enable Not Ready Path
          </label>
        </div>
        {draftConfig.isNotReadyPathEnabled ? (
          <div className="space-y-2">
            {draftConfig.notReadyPathSteps.map((stepId, index) => (
              <div key={`not-ready-step-${index}`} className="flex items-center gap-2">
                <select
                  value={stepId}
                  onChange={(event) =>
                    updatePathStep('notReadyPathSteps', index, event.target.value as WorkflowStepId)
                  }
                  disabled={isSaving}
                  className="px-3 py-2 border border-gray-300 rounded-md text-sm"
                >
                  {pipelineStepOptions.map((pipelineStepId) => (
                    <option key={`not-ready-option-${pipelineStepId}`} value={pipelineStepId}>
                      {getStepLabel(pipelineStepId)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => movePathStep('notReadyPathSteps', index, 'up')}
                  disabled={isSaving || index === 0}
                  className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
                >
                  Up
                </button>
                <button
                  type="button"
                  onClick={() => movePathStep('notReadyPathSteps', index, 'down')}
                  disabled={isSaving || index === draftConfig.notReadyPathSteps.length - 1}
                  className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
                >
                  Down
                </button>
                <button
                  type="button"
                  onClick={() => removePathStep('notReadyPathSteps', index)}
                  disabled={isSaving || draftConfig.notReadyPathSteps.length <= 1}
                  className="text-xs px-2 py-1 border rounded-md disabled:opacity-50"
                >
                  Remove
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={() => addPathStep('notReadyPathSteps')}
              disabled={isSaving || !canAddNotReadyPathStep}
              className="text-xs px-3 py-1 border rounded-md"
            >
              Add Not Ready Path Step
            </button>
          </div>
        ) : (
          <p className="text-sm text-gray-500">Not Ready path is disabled.</p>
        )}
      </section>

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => onSave(draftConfig)}
          disabled={isSaving}
          className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Workflow Blueprint'}
        </button>
        {saveMessage && <span className="text-sm text-green-700">✓ {saveMessage}</span>}
      </div>
      {saveErrorMessage && (
        <div className="bg-red-50 border border-red-200 text-red-800 px-3 py-2 rounded-md text-sm">
          {saveErrorMessage}
        </div>
      )}
    </div>
  );
}

// ── Gap Analysis info panel ─────────────────────────────────────────────────

/**
 * GapAnalysisPanel — read-only informational panel explaining how the gap
 * analysis system works and how keyword configuration affects the questions asked.
 */
function GapAnalysisPanel() {
  return (
    <div className="max-w-3xl space-y-6">
      <div className="bg-blue-50 border border-blue-200 rounded-lg p-5">
        <h3 className="text-sm font-semibold text-blue-900 mb-2">What is Gap Analysis?</h3>
        <p className="text-sm text-blue-800">
          When the AI validates a ticket and detects that required information is missing or unclear,
          it generates targeted "gap questions" and sends them to the configured communication channels
          (Discord, Teams, Slack, or Webex) while the workflow pauses for a human response.
        </p>
      </div>

      <section>
        <h3 className="text-base font-semibold text-gray-900 mb-3">How It Works</h3>
        <ol className="space-y-3 text-sm text-gray-700">
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">1</span>
            <span>A new ticket arrives from ServiceNow and passes the minimum word count check</span>
          </li>
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">2</span>
            <span>The keyword scanner checks for business value, user persona, and acceptance criteria phrases</span>
          </li>
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">3</span>
            <span>If keywords are missing, the AI generates gap questions (up to the configured maximum)</span>
          </li>
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">4</span>
            <span>The questions are posted to the configured communication channel and a stop event is queued in Approvals</span>
          </li>
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">5</span>
            <span>The conversation can continue back-and-forth until the missing details are answered clearly</span>
          </li>
          <li className="flex gap-3">
            <span className="flex-shrink-0 w-6 h-6 bg-blue-100 text-blue-700 rounded-full text-xs font-bold flex items-center justify-center">6</span>
            <span>After a valid response is captured, the runner resumes the same workflow and updates the ticket with the new context</span>
          </li>
        </ol>
      </section>

      <section>
        <h3 className="text-base font-semibold text-gray-900 mb-3">Tuning the Keywords</h3>
        <p className="text-sm text-gray-600 mb-3">
          The keyword lists in the <strong>Validation Rules</strong> tab directly affect which gap
          questions get asked. A keyword list that is too narrow will cause the AI to ask too many
          questions; one that is too broad will let poorly-defined tickets slip through.
        </p>
        <div className="bg-gray-50 border border-gray-200 rounded-lg p-4 space-y-2 text-sm text-gray-700">
          <p>✅ <strong>Good keyword:</strong> "business value" — specific enough to confirm intent</p>
          <p>⚠️ <strong>Too broad:</strong> "the" — will match almost every ticket</p>
          <p>⚠️ <strong>Too narrow:</strong> "generates 40% ROI" — will miss valid tickets</p>
        </div>
      </section>

      <section>
        <h3 className="text-base font-semibold text-gray-900 mb-3">Legacy Workflows</h3>
        <p className="text-sm text-gray-600">
          The table below shows workflow definitions managed by the legacy API.
          Use the <strong>Validation Rules</strong> tab to configure the active AI validation settings.
        </p>
      </section>
    </div>
  );
}

// ── Legacy Workflow Table ────────────────────────────────────────────────────

interface LegacyWorkflowTableProps {
  workflows: Workflow[];
  isLoading: boolean;
  onDelete: (workflowId: string) => Promise<void>;
}

/** Formats an ISO date string into a short human-readable date (e.g., "Jan 15, 2024") */
function formatShortDate(dateString: string): string {
  return new Date(dateString).toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

/**
 * LegacyWorkflowTable — read-only view of legacy workflow definitions from the
 * original API. Maintained for backwards compatibility; new validation is config-driven.
 */
function LegacyWorkflowTable({ workflows, isLoading, onDelete }: LegacyWorkflowTableProps) {
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDeleteClick = async (workflow: Workflow) => {
    if (!window.confirm(`Delete workflow "${workflow.name}"? This cannot be undone.`)) {
      return;
    }
    setDeletingId(workflow.id);
    try {
      await onDelete(workflow.id);
    } finally {
      setDeletingId(null);
    }
  };

  if (isLoading) {
    return <p className="text-sm text-gray-500 mt-4">Loading legacy workflows...</p>;
  }

  if (workflows.length === 0) {
    return <p className="text-sm text-gray-400 italic mt-4">No legacy workflows configured.</p>;
  }

  return (
    <div className="mt-4 bg-white border border-gray-200 rounded-lg overflow-hidden">
      <table className="w-full divide-y divide-gray-200 text-sm">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Name</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Rules</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Gap Qs</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Created</th>
            <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {workflows.map((workflow) => (
            <tr key={workflow.id} className={deletingId === workflow.id ? 'opacity-50' : ''}>
              <td className="px-4 py-3 font-medium text-gray-900">{workflow.name}</td>
              <td className="px-4 py-3 text-gray-500">{workflow.validationRules.length}</td>
              <td className="px-4 py-3 text-gray-500">{workflow.gapQuestions.length}</td>
              <td className="px-4 py-3 text-gray-500">{formatShortDate(workflow.createdAt)}</td>
              <td className="px-4 py-3 text-right">
                <button
                  onClick={() => handleDeleteClick(workflow)}
                  disabled={deletingId === workflow.id}
                  className="text-xs bg-red-50 text-red-700 px-3 py-1 rounded-md hover:bg-red-100 disabled:opacity-50"
                >
                  {deletingId === workflow.id ? 'Deleting...' : 'Delete'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── Main page component ─────────────────────────────────────────────────────

/**
 * WorkflowEditor — two-tab page for managing AI validation rules and reviewing
 * the gap analysis system. The Validation Rules tab saves to the real config API.
 */
export default function WorkflowEditor() {
  const [activeTabId, setActiveTabId] = useState<EditorTabId>('validation');
  const [validationConfig, setValidationConfig] = useState<ValidationConfig>(DEFAULT_VALIDATION_CONFIG);
  const [workflowBlueprintConfig, setWorkflowBlueprintConfig] = useState<WorkflowBlueprintConfig>(
    DEFAULT_WORKFLOW_BLUEPRINT,
  );
  const [isLoadingConfig, setIsLoadingConfig] = useState(true);
  const [isSavingConfig, setIsSavingConfig] = useState(false);
  const [isSavingWorkflowBlueprint, setIsSavingWorkflowBlueprint] = useState(false);
  const [workflowBuilderSaveMessage, setWorkflowBuilderSaveMessage] = useState<string | null>(null);
  const [workflowBuilderErrorMessage, setWorkflowBuilderErrorMessage] = useState<string | null>(null);
  const [configErrorMessage, setConfigErrorMessage] = useState<string | null>(null);

  const [legacyWorkflows, setLegacyWorkflows] = useState<Workflow[]>([]);
  const [isLoadingWorkflows, setIsLoadingWorkflows] = useState(false);

  const fetchValidationConfig = async () => {
    setIsLoadingConfig(true);
    setConfigErrorMessage(null);
    try {
      const fetchedConfig = await getAdminConfig();
      setValidationConfig(fetchedConfig.validation);
      setWorkflowBlueprintConfig(fetchedConfig.workflowBlueprint ?? DEFAULT_WORKFLOW_BLUEPRINT);
    } catch {
      setConfigErrorMessage('Failed to load validation configuration. Using defaults.');
    } finally {
      setIsLoadingConfig(false);
    }
  };

  const fetchLegacyWorkflows = async () => {
    setIsLoadingWorkflows(true);
    try {
      const fetchedWorkflows = await getWorkflows();
      setLegacyWorkflows(fetchedWorkflows);
    } finally {
      setIsLoadingWorkflows(false);
    }
  };

  useEffect(() => {
    fetchValidationConfig();
  }, []);

  // Only fetch legacy workflows when the gap analysis tab is shown
  useEffect(() => {
    if (activeTabId === 'gap-analysis' && legacyWorkflows.length === 0) {
      fetchLegacyWorkflows();
    }
  }, [activeTabId]);

  const handleSaveValidation = async (config: ValidationConfig) => {
    setIsSavingConfig(true);
    setConfigErrorMessage(null);
    try {
      const savedConfig = await saveValidationConfig(config);
      setValidationConfig(savedConfig);
    } catch {
      setConfigErrorMessage('Failed to save validation rules. Please try again.');
      throw new Error('Save failed');
    } finally {
      setIsSavingConfig(false);
    }
  };

  const handleSaveWorkflowBlueprint = async (config: WorkflowBlueprintConfig) => {
    setIsSavingWorkflowBlueprint(true);
    setWorkflowBuilderSaveMessage(null);
    setWorkflowBuilderErrorMessage(null);
    try {
      const savedWorkflowBlueprint = await saveWorkflowBlueprintConfig(config);
      setWorkflowBlueprintConfig(savedWorkflowBlueprint);
      setWorkflowBuilderSaveMessage('Workflow blueprint saved successfully.');
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to save workflow blueprint. Please try again.';
      setWorkflowBuilderErrorMessage(message);
    } finally {
      setIsSavingWorkflowBlueprint(false);
    }
  };

  const handleDeleteLegacyWorkflow = async (workflowId: string) => {
    await deleteWorkflow(workflowId);
    setLegacyWorkflows((previous) => previous.filter((workflow) => workflow.id !== workflowId));
  };

  return (
    <div className="p-6 max-w-5xl">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Workflow Editor</h1>
        <p className="text-sm text-gray-600 mt-1">
          Configure AI validation keyword lists, workflow blueprint paths, and review the gap analysis system
        </p>
      </div>

      {configErrorMessage && (
        <div className="mb-4 bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm">
          {configErrorMessage}
        </div>
      )}

      <TabBar
        tabs={[...EDITOR_TABS]}
        activeTabId={activeTabId}
        onTabChange={(tabId) => setActiveTabId(tabId as EditorTabId)}
      />

      {activeTabId === 'validation' && (
        isLoadingConfig ? (
          <p className="text-gray-600 py-8">Loading validation config...</p>
        ) : (
          <ValidationTab
            initialConfig={validationConfig}
            isSaving={isSavingConfig}
            onSave={handleSaveValidation}
          />
        )
      )}

      {activeTabId === 'gap-analysis' && (
        <div>
          <GapAnalysisPanel />
          <LegacyWorkflowTable
            workflows={legacyWorkflows}
            isLoading={isLoadingWorkflows}
            onDelete={handleDeleteLegacyWorkflow}
          />
        </div>
      )}

      {activeTabId === 'workflow-builder' && (
        isLoadingConfig ? (
          <p className="text-gray-600 py-8">Loading workflow blueprint config...</p>
        ) : (
          <WorkflowBuilderTab
            initialConfig={workflowBlueprintConfig}
            isSaving={isSavingWorkflowBlueprint}
            onSave={handleSaveWorkflowBlueprint}
            saveMessage={workflowBuilderSaveMessage}
            saveErrorMessage={workflowBuilderErrorMessage}
          />
        )
      )}
    </div>
  );
}
