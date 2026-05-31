// WorkflowEditor — configure AI validation rules and keyword lists for ticket analysis.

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
import { InfoTip } from '../components/Tooltip';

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
  dorLlmPrompt: '',
  gapQuestionPrompt: '',
};

const WORKFLOW_STEP_CATALOG: ReadonlyArray<{ id: WorkflowStepId; label: string; icon: string; tip: string }> = [
  { id: 'intake', label: 'Intake', icon: '⬇', tip: 'The first step — picks up the ticket from ServiceNow.' },
  { id: 'validation', label: 'Validation', icon: '✓', tip: 'Checks whether the ticket has all the required information using keyword matching and AI.' },
  { id: 'gap_analysis', label: 'Gap Analysis', icon: '?', tip: 'Figures out what is missing from the ticket and generates questions to ask the Product Owner.' },
  { id: 'hitl_pause', label: 'HITL Pause', icon: '⏸', tip: 'Stops the workflow and waits for a human to review and reply before continuing.' },
  { id: 'jira_create', label: 'Jira Create', icon: '◈', tip: 'Creates a new Jira issue with all the ticket information.' },
  { id: 'servicenow_writeback', label: 'ServiceNow Writeback', icon: '↩', tip: 'Updates the original ServiceNow ticket to say it has been processed.' },
];

const OPTIONAL_PIPELINE_STEP_IDS: WorkflowStepId[] = [
  'gap_analysis',
  'hitl_pause',
  'jira_create',
  'servicenow_writeback',
];

const DEFAULT_WORKFLOW_BLUEPRINT: WorkflowBlueprintConfig = {
  pipelineSteps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
  isNotReadyPathEnabled: true,
  readyPathSteps: ['jira_create', 'servicenow_writeback'],
  notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
};

const MIN_WORDS_LOWER_BOUND = 5;
const MAX_WORDS_UPPER_BOUND = 500;
const MAX_GAP_QUESTIONS_LOWER_BOUND = 1;
const MAX_GAP_QUESTIONS_UPPER_BOUND = 10;

// ── Shared dark-styled form components ──────────────────────────────────────

interface DarkInputProps extends React.InputHTMLAttributes<HTMLInputElement> {}
function DarkInput({ className, ...props }: DarkInputProps) {
  return (
    <input
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm
        bg-white border border-gray-300 text-gray-900 placeholder-gray-400
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    />
  );
}

interface DarkSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {}
function DarkSelect({ className, children, ...props }: DarkSelectProps) {
  return (
    <select
      {...props}
      className={`px-3 py-2 rounded-lg text-sm appearance-none
        bg-white border border-gray-300 text-gray-900
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    >
      {children}
    </select>
  );
}

// ── Validation Rules tab ────────────────────────────────────────────────────

function getStepLabel(stepId: WorkflowStepId): string {
  return WORKFLOW_STEP_CATALOG.find((s) => s.id === stepId)?.label ?? stepId;
}

function getStepIcon(stepId: WorkflowStepId): string {
  return WORKFLOW_STEP_CATALOG.find((s) => s.id === stepId)?.icon ?? '•';
}

interface ValidationTabProps {
  initialConfig: ValidationConfig;
  isSaving: boolean;
  onSave: (config: ValidationConfig) => Promise<void>;
}

function ValidationTab({ initialConfig, isSaving, onSave }: ValidationTabProps) {
  const [formValues, setFormValues] = useState<ValidationConfig>(initialConfig);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setFormValues(initialConfig);
  }, [initialConfig]);

  const handleKeywordsChange = (
    field: keyof Pick<ValidationConfig, 'businessValueKeywords' | 'userPersonaKeywords' | 'acceptanceCriteriaKeywords'>,
    updatedKeywords: string[]
  ) => {
    setFormValues((prev) => ({ ...prev, [field]: updatedKeywords }));
    setSaveSuccessMessage(null);
  };

  const handleThresholdChange = (field: 'minWordsForLlm' | 'maxGapQuestions', rawValue: string) => {
    const parsed = parseInt(rawValue, 10);
    if (!isNaN(parsed)) {
      setFormValues((prev) => ({ ...prev, [field]: parsed }));
      setSaveSuccessMessage(null);
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('Validation rules saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5 max-w-3xl">
      <p className="text-sm text-gray-400">
        These keyword lists tell the AI which phrases indicate a complete, well-structured ticket.
        Tickets missing keywords from these categories will trigger gap questions.
      </p>

      {/* Keyword Lists */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-5 space-y-6">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
          Keyword Lists
          <InfoTip tip="Words or phrases that the AI looks for in a ticket. If a ticket does not contain any of these, the AI will ask for more information." />
        </h3>

        {(
          [
            {
              field: 'businessValueKeywords' as const,
              label: 'Business Value Keywords',
              tip: 'At least one of these words must be in the ticket to prove it explains why the work matters. Example: "saves cost" or "increases revenue".',
              desc: 'At least one of these phrases must appear to confirm the ticket explains its business value.',
            },
            {
              field: 'userPersonaKeywords' as const,
              label: 'User Persona Keywords',
              tip: 'Words that show the ticket describes who will use the feature. Example: "as a manager" or "as a customer".',
              desc: 'Phrases indicating the ticket describes who the feature is for.',
            },
            {
              field: 'acceptanceCriteriaKeywords' as const,
              label: 'Acceptance Criteria Keywords',
              tip: 'Words that show the ticket includes rules for how to know when it is done. Example: "given... when... then..." or "must".',
              desc: 'Phrases indicating the ticket contains testable acceptance criteria.',
            },
          ]
        ).map(({ field, label, tip, desc }) => (
          <div key={field}>
            <label className="block text-sm font-medium text-gray-200 mb-0.5 flex items-center">
              {label}
              <InfoTip tip={tip} />
            </label>
            <p className="text-xs text-gray-500 mb-2">{desc}</p>
            <TagListEditor
              tags={formValues[field]}
              onChange={(updated) => handleKeywordsChange(field, updated)}
              placeholder="Add keyword..."
              inputLabel={label}
              isDisabled={isSaving}
            />
          </div>
        ))}
      </div>

      {/* Thresholds */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-5 space-y-4">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
          Thresholds
          <InfoTip tip="Numbers that control when the AI starts doing its checks and how many questions it will ask." />
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <label htmlFor="min-words-llm" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Minimum Words Before AI Validation
              <InfoTip tip="Tickets shorter than this many words are rejected immediately, without even asking the AI. This saves money and time on tickets that are clearly too short to process." />
            </label>
            <DarkInput
              id="min-words-llm"
              type="number"
              min={MIN_WORDS_LOWER_BOUND}
              max={MAX_WORDS_UPPER_BOUND}
              value={formValues.minWordsForLlm}
              onChange={(e) => handleThresholdChange('minWordsForLlm', e.target.value)}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Tickets shorter than this word count skip the AI (saves cost)</p>
          </div>
          <div>
            <label htmlFor="max-gap-questions" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Max Gap Questions Per Ticket
              <InfoTip tip="The most questions the AI will ask for any single ticket before it gives up and escalates to a human. Keeps conversations from going on too long." />
            </label>
            <DarkInput
              id="max-gap-questions"
              type="number"
              min={MAX_GAP_QUESTIONS_LOWER_BOUND}
              max={MAX_GAP_QUESTIONS_UPPER_BOUND}
              value={formValues.maxGapQuestions}
              onChange={(e) => handleThresholdChange('maxGapQuestions', e.target.value)}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Maximum questions the AI will ask per ticket before escalating</p>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Rules'}
        </button>
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-emerald-400">✓ {saveSuccessMessage}</span>
        )}
      </div>
    </form>
  );
}

// ── Workflow Builder tab ─────────────────────────────────────────────────────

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

  const prunePathStepsToPipeline = (pathSteps: WorkflowStepId[], pipelineSteps: WorkflowStepId[]): WorkflowStepId[] =>
    pathSteps.filter((s) => pipelineSteps.includes(s));

  const chooseDefaultPathStep = (pipelineSteps: WorkflowStepId[]): WorkflowStepId | null => {
    if (pipelineSteps.includes('jira_create')) return 'jira_create';
    return pipelineSteps[0] ?? null;
  };

  useEffect(() => {
    setDraftConfig(initialConfig);
  }, [initialConfig]);

  const selectedOptionalSteps = draftConfig.pipelineSteps.filter((s) => OPTIONAL_PIPELINE_STEP_IDS.includes(s));

  const togglePipelineStep = (stepId: WorkflowStepId, isEnabled: boolean) => {
    setDraftConfig((prev) => {
      const locked: WorkflowStepId[] = ['intake', 'validation'];
      const existing = prev.pipelineSteps.filter((s) => OPTIONAL_PIPELINE_STEP_IDS.includes(s));
      const next = isEnabled
        ? existing.includes(stepId) ? existing : [...existing, stepId]
        : existing.filter((s) => s !== stepId);
      const nextPipeline: WorkflowStepId[] = [...locked, ...next];
      return {
        ...prev,
        pipelineSteps: nextPipeline,
        readyPathSteps: prunePathStepsToPipeline(prev.readyPathSteps, nextPipeline),
        notReadyPathSteps: prunePathStepsToPipeline(prev.notReadyPathSteps, nextPipeline),
      };
    });
  };

  const moveOptionalPipelineStep = (stepId: WorkflowStepId, direction: 'up' | 'down') => {
    setDraftConfig((prev) => {
      const locked: WorkflowStepId[] = ['intake', 'validation'];
      const existing = prev.pipelineSteps.filter((s) => OPTIONAL_PIPELINE_STEP_IDS.includes(s));
      const idx = existing.indexOf(stepId);
      if (idx < 0) return prev;
      const targetIdx = direction === 'up' ? idx - 1 : idx + 1;
      if (targetIdx < 0 || targetIdx >= existing.length) return prev;
      const reordered = [...existing];
      [reordered[idx], reordered[targetIdx]] = [reordered[targetIdx], reordered[idx]];
      const nextPipeline: WorkflowStepId[] = [...locked, ...reordered];
      return {
        ...prev,
        pipelineSteps: nextPipeline,
        readyPathSteps: prunePathStepsToPipeline(prev.readyPathSteps, nextPipeline),
        notReadyPathSteps: prunePathStepsToPipeline(prev.notReadyPathSteps, nextPipeline),
      };
    });
  };

  const updatePathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps', stepIndex: number, stepId: WorkflowStepId) => {
    setDraftConfig((prev) => {
      const next = [...prev[pathName]];
      next[stepIndex] = stepId;
      return { ...prev, [pathName]: next };
    });
  };

  const addPathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps') => {
    setDraftConfig((prev) => {
      const defaultStepId = chooseDefaultPathStep(prev.pipelineSteps);
      if (!defaultStepId) return prev;
      return { ...prev, [pathName]: [...prev[pathName], defaultStepId] };
    });
  };

  const removePathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps', stepIndex: number) => {
    setDraftConfig((prev) => ({
      ...prev,
      [pathName]: prev[pathName].filter((_, i) => i !== stepIndex),
    }));
  };

  const movePathStep = (pathName: 'readyPathSteps' | 'notReadyPathSteps', stepIndex: number, direction: 'up' | 'down') => {
    setDraftConfig((prev) => {
      const next = [...prev[pathName]];
      const targetIdx = direction === 'up' ? stepIndex - 1 : stepIndex + 1;
      if (targetIdx < 0 || targetIdx >= next.length) return prev;
      [next[stepIndex], next[targetIdx]] = [next[targetIdx], next[stepIndex]];
      return { ...prev, [pathName]: next };
    });
  };

  const pipelineStepOptions = draftConfig.pipelineSteps;
  const canAddPathStep = chooseDefaultPathStep(draftConfig.pipelineSteps) !== null;

  const stepButtonClass = "text-xs px-2.5 py-1 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-30 transition-colors";

  return (
    <div className="space-y-5 max-w-4xl">
      {/* Guide banner */}
      <div className="bg-indigo-500/5 border border-indigo-500/20 rounded-xl p-5 space-y-2">
        <h3 className="text-sm font-semibold text-indigo-300">Workflow Builder Guide</h3>
        <p className="text-sm text-indigo-200/70">
          This page controls what happens after Intake and Validation. Turn optional steps on or off, then set the order for Ready and Not Ready paths.
        </p>
        <ol className="space-y-1 text-sm text-indigo-200/60 list-decimal list-inside">
          <li>Turn optional steps on or off in <strong className="text-indigo-200">Pipeline Steps</strong>.</li>
          <li>Use <strong className="text-indigo-200">Up/Down</strong> to set the execution order.</li>
          <li>Set the step sequence for the <strong className="text-indigo-200">Ready Path</strong> when a ticket is complete.</li>
          <li>Set the step sequence for the <strong className="text-indigo-200">Not Ready Path</strong> when details are missing.</li>
        </ol>
      </div>

      {/* Path overview cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border border-emerald-400/20 bg-emerald-400/5 rounded-xl p-4">
          <h4 className="text-sm font-semibold text-emerald-300 mb-1">Ready Path (complete ticket)</h4>
          <p className="text-xs text-emerald-200/60">Use for tickets that pass review and should move into engineering execution.</p>
        </div>
        <div className="border border-amber-400/20 bg-amber-400/5 rounded-xl p-4">
          <h4 className="text-sm font-semibold text-amber-300 mb-1">Not Ready Path (needs clarification)</h4>
          <p className="text-xs text-amber-200/60">Use to ask questions, pause for Product Owner input, and resume once gaps are resolved.</p>
        </div>
      </div>

      {/* Guardrails */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-4">
        <h4 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-2">Save-time guardrails</h4>
        <ul className="text-xs text-gray-500 space-y-1 list-disc list-inside">
          <li>Intake and Validation stay first and cannot be removed.</li>
          <li>Ready path must include Jira Create before ServiceNow Writeback.</li>
          <li>If enabled, Not Ready path must include Gap Analysis and end at HITL Pause.</li>
        </ul>
      </div>

      {/* Pipeline Steps */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-5 space-y-4">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
          Pipeline Steps
          <InfoTip tip="The full list of steps available in the workflow. Intake and Validation are always on. You can turn the others on or off." />
        </h3>
        <div className="text-xs text-gray-500">Locked steps (always on): Intake → Validation</div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
          {OPTIONAL_PIPELINE_STEP_IDS.map((stepId) => {
            const isEnabled = selectedOptionalSteps.includes(stepId);
            const catalogItem = WORKFLOW_STEP_CATALOG.find((s) => s.id === stepId);
            return (
              <label key={stepId} className="flex items-center gap-2.5 text-sm text-gray-300 cursor-pointer hover:text-gray-100 transition-colors">
                <input
                  type="checkbox"
                  checked={isEnabled}
                  onChange={(e) => togglePipelineStep(stepId, e.target.checked)}
                  disabled={isSaving}
                  className="accent-cyan-400"
                />
                <span className="text-gray-500">{catalogItem?.icon}</span>
                {getStepLabel(stepId)}
                {catalogItem?.tip && <InfoTip tip={catalogItem.tip} />}
              </label>
            );
          })}
        </div>
        {/* Ordered step list */}
        {selectedOptionalSteps.length > 0 && (
          <div className="space-y-2 mt-2">
            {selectedOptionalSteps.map((stepId, index) => (
              <div key={stepId} className="flex items-center justify-between border border-gray-700 rounded-lg px-3 py-2 bg-gray-800/50">
                <div className="flex items-center gap-2">
                  <span className="text-gray-500 text-xs">{getStepIcon(stepId)}</span>
                  <span className="text-sm text-gray-200">{getStepLabel(stepId)}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button type="button" onClick={() => moveOptionalPipelineStep(stepId, 'up')} disabled={isSaving || index === 0} className={stepButtonClass}>Up</button>
                  <button type="button" onClick={() => moveOptionalPipelineStep(stepId, 'down')} disabled={isSaving || index === selectedOptionalSteps.length - 1} className={stepButtonClass}>Down</button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Ready Path Steps */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-5 space-y-3">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
          Ready Path Steps
          <InfoTip tip="The steps the AI runs when a ticket has all the information it needs and is ready to go to engineering." />
        </h3>
        <div className="space-y-2">
          {draftConfig.readyPathSteps.map((stepId, index) => (
            <div key={`ready-step-${index}`} className="flex items-center gap-2">
              <DarkSelect
                value={stepId}
                onChange={(e) => updatePathStep('readyPathSteps', index, e.target.value as WorkflowStepId)}
                disabled={isSaving}
              >
                {pipelineStepOptions.map((id) => (
                  <option key={`ready-opt-${id}`} value={id}>{getStepLabel(id)}</option>
                ))}
              </DarkSelect>
              <button type="button" onClick={() => movePathStep('readyPathSteps', index, 'up')} disabled={isSaving || index === 0} className={stepButtonClass}>Up</button>
              <button type="button" onClick={() => movePathStep('readyPathSteps', index, 'down')} disabled={isSaving || index === draftConfig.readyPathSteps.length - 1} className={stepButtonClass}>Down</button>
              <button type="button" onClick={() => removePathStep('readyPathSteps', index)} disabled={isSaving || draftConfig.readyPathSteps.length <= 1} className="text-xs px-2.5 py-1 bg-rose-500/10 border border-rose-500/30 text-rose-400 rounded-lg hover:bg-rose-500/20 disabled:opacity-30 transition-colors">Remove</button>
            </div>
          ))}
          <button type="button" onClick={() => addPathStep('readyPathSteps')} disabled={isSaving || !canAddPathStep} className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-50 transition-colors">
            + Add Ready Path Step
          </button>
        </div>
      </div>

      {/* Not Ready Path Steps */}
      <div className="bg-gray-800/30 border border-gray-800 rounded-xl p-5 space-y-3">
        <div className="flex items-center gap-4 flex-wrap">
          <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
            Not Ready Path Steps
            <InfoTip tip="The steps the AI runs when a ticket is missing information and needs the Product Owner to fill in the gaps first." />
          </h3>
          <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer hover:text-gray-200 transition-colors">
            <input
              type="checkbox"
              checked={draftConfig.isNotReadyPathEnabled}
              onChange={(e) =>
                setDraftConfig((prev) => ({
                  ...prev,
                  isNotReadyPathEnabled: e.target.checked,
                  notReadyPathSteps: e.target.checked ? prev.notReadyPathSteps : [],
                }))
              }
              disabled={isSaving}
              className="accent-cyan-400"
            />
            Enable Not Ready Path
          </label>
        </div>
        {draftConfig.isNotReadyPathEnabled ? (
          <div className="space-y-2">
            {draftConfig.notReadyPathSteps.map((stepId, index) => (
              <div key={`not-ready-step-${index}`} className="flex items-center gap-2">
                <DarkSelect
                  value={stepId}
                  onChange={(e) => updatePathStep('notReadyPathSteps', index, e.target.value as WorkflowStepId)}
                  disabled={isSaving}
                >
                  {pipelineStepOptions.map((id) => (
                    <option key={`nr-opt-${id}`} value={id}>{getStepLabel(id)}</option>
                  ))}
                </DarkSelect>
                <button type="button" onClick={() => movePathStep('notReadyPathSteps', index, 'up')} disabled={isSaving || index === 0} className={stepButtonClass}>Up</button>
                <button type="button" onClick={() => movePathStep('notReadyPathSteps', index, 'down')} disabled={isSaving || index === draftConfig.notReadyPathSteps.length - 1} className={stepButtonClass}>Down</button>
                <button type="button" onClick={() => removePathStep('notReadyPathSteps', index)} disabled={isSaving || draftConfig.notReadyPathSteps.length <= 1} className="text-xs px-2.5 py-1 bg-rose-500/10 border border-rose-500/30 text-rose-400 rounded-lg hover:bg-rose-500/20 disabled:opacity-30 transition-colors">Remove</button>
              </div>
            ))}
            <button type="button" onClick={() => addPathStep('notReadyPathSteps')} disabled={isSaving || !canAddPathStep} className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-50 transition-colors">
              + Add Not Ready Path Step
            </button>
          </div>
        ) : (
          <p className="text-sm text-gray-500">Not Ready path is disabled.</p>
        )}
      </div>

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => onSave(draftConfig)}
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Workflow Blueprint'}
        </button>
        {saveMessage && <span className="text-sm text-emerald-400">✓ {saveMessage}</span>}
      </div>
      {saveErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-3 py-2 rounded-xl text-sm">
          {saveErrorMessage}
        </div>
      )}
    </div>
  );
}

// ── Gap Analysis prompt editor ────────────────────────────────────────────────

interface GapAnalysisPanelProps {
  initialConfig: ValidationConfig | null;
}

function GapAnalysisPanel({ initialConfig }: GapAnalysisPanelProps) {
  const [dorPrompt, setDorPrompt] = useState(initialConfig?.dorLlmPrompt ?? '');
  const [gapPrompt, setGapPrompt] = useState(initialConfig?.gapQuestionPrompt ?? '');
  const [isSaving, setIsSaving] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saved' | 'error'>('idle');

  // Sync if parent config loads after mount
  useEffect(() => {
    if (initialConfig) {
      setDorPrompt(initialConfig.dorLlmPrompt);
      setGapPrompt(initialConfig.gapQuestionPrompt);
    }
  }, [initialConfig]);

  async function handleSave() {
    if (!initialConfig) return;
    setIsSaving(true);
    setSaveStatus('idle');
    try {
      await saveValidationConfig({
        ...initialConfig,
        dorLlmPrompt: dorPrompt,
        gapQuestionPrompt: gapPrompt,
      });
      setSaveStatus('saved');
      setTimeout(() => setSaveStatus('idle'), 3000);
    } catch {
      setSaveStatus('error');
    } finally {
      setIsSaving(false);
    }
  }

  const labelCls = 'block text-xs font-medium text-gray-400 dark:text-gray-400 uppercase tracking-wider mb-1.5 flex items-center gap-1';
  const textareaCls = `w-full px-3 py-2.5 rounded-lg text-sm font-mono leading-relaxed resize-y
    bg-white border border-gray-300 text-gray-900 placeholder-gray-400
    dark:bg-gray-900 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
    focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
    disabled:opacity-50`;

  return (
    <div className="max-w-3xl space-y-6">
      {/* Context banner */}
      <div className="bg-indigo-500/5 border border-indigo-500/20 rounded-xl p-4 text-sm text-indigo-200/70 dark:text-indigo-300/70">
        These prompts are sent verbatim to the AI during validation and question generation.
        Edit them to match your team's Definition of Ready — no code changes needed.
        Changes take effect on the next workflow run.
      </div>

      {/* DoR evaluation prompt */}
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5 space-y-3">
        <h3 className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
          DoR Evaluation Prompt
        </h3>
        <label className={labelCls}>
          AI system instruction
          <InfoTip tip="This is the exact instruction the AI reads before deciding if a ticket is ready. It describes what 'ready' means. The {schema} placeholder is replaced automatically with the required response format — keep it in your prompt." />
        </label>
        <textarea
          rows={9}
          value={dorPrompt}
          onChange={(e) => setDorPrompt(e.target.value)}
          disabled={isSaving || !initialConfig}
          className={textareaCls}
          spellCheck={false}
        />
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Required placeholder: <code className="text-cyan-600 dark:text-cyan-400">{'{{schema}}'}</code> — the AI uses this to know what JSON to return.
        </p>
      </div>

      {/* Gap question generation prompt */}
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5 space-y-3">
        <h3 className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
          Gap Question Prompt
        </h3>
        <label className={labelCls}>
          Question generation instruction
          <InfoTip tip="When a ticket is missing required information, the AI uses this prompt to write specific questions for the Product Owner. It has access to the ticket content and the missing criteria list." />
        </label>
        <textarea
          rows={12}
          value={gapPrompt}
          onChange={(e) => setGapPrompt(e.target.value)}
          disabled={isSaving || !initialConfig}
          className={textareaCls}
          spellCheck={false}
        />
        <div className="text-xs text-gray-500 dark:text-gray-500 space-y-0.5">
          <p>Available placeholders (replaced at runtime):</p>
          <ul className="ml-3 space-y-0.5 font-mono text-cyan-600 dark:text-cyan-400">
            <li>{'{{title}}'} — ticket title</li>
            <li>{'{{description}}'} — ticket description</li>
            <li>{'{{criteria_list}}'} — list of missing DoR criteria</li>
            <li>{'{{count}}'} — maximum number of questions to generate</li>
          </ul>
        </div>
      </div>

      {/* Save */}
      <div className="flex items-center gap-4">
        <button
          onClick={handleSave}
          disabled={isSaving || !initialConfig}
          className="px-5 py-2 rounded-lg text-sm font-semibold transition-all duration-150
            bg-cyan-500 hover:bg-cyan-400 text-gray-950
            disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isSaving ? 'Saving…' : 'Save Prompts'}
        </button>
        {saveStatus === 'saved' && (
          <span className="text-sm text-emerald-400">✓ Saved — takes effect on next workflow run</span>
        )}
        {saveStatus === 'error' && (
          <span className="text-sm text-rose-400">Save failed — check the console</span>
        )}
      </div>
    </div>
  );
}

// ── Legacy Workflow Table ────────────────────────────────────────────────────

interface LegacyWorkflowTableProps {
  workflows: Workflow[];
  isLoading: boolean;
  onDelete: (workflowId: string) => Promise<void>;
}

function formatShortDate(dateString: string): string {
  return new Date(dateString).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
}

function LegacyWorkflowTable({ workflows, isLoading, onDelete }: LegacyWorkflowTableProps) {
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDeleteClick = async (workflow: Workflow) => {
    if (!window.confirm(`Delete workflow "${workflow.name}"? This cannot be undone.`)) return;
    setDeletingId(workflow.id);
    try {
      await onDelete(workflow.id);
    } finally {
      setDeletingId(null);
    }
  };

  if (isLoading) {
    return <div className="h-16 bg-gray-900 border border-gray-800 rounded-xl mt-4 animate-pulse" />;
  }

  if (workflows.length === 0) {
    return (
      <div className="mt-4 bg-gray-900 border border-gray-800 rounded-xl py-10 text-center">
        <p className="text-sm text-gray-500">No legacy workflows configured.</p>
      </div>
    );
  }

  return (
    <div className="mt-4 bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-gray-800">
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Name</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Rules</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Gap Qs</th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Created</th>
            <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-800/50">
          {workflows.map((workflow) => (
            <tr key={workflow.id} className={`hover:bg-gray-800/30 transition-colors ${deletingId === workflow.id ? 'opacity-50' : ''}`}>
              <td className="px-4 py-3 font-medium text-gray-200">{workflow.name}</td>
              <td className="px-4 py-3 text-gray-400">{workflow.validationRules.length}</td>
              <td className="px-4 py-3 text-gray-400">{workflow.gapQuestions.length}</td>
              <td className="px-4 py-3 text-gray-500">{formatShortDate(workflow.createdAt)}</td>
              <td className="px-4 py-3 text-right">
                <button
                  onClick={() => handleDeleteClick(workflow)}
                  disabled={deletingId === workflow.id}
                  className="text-xs bg-rose-500/10 text-rose-400 border border-rose-500/30 px-3 py-1 rounded-lg hover:bg-rose-500/20 disabled:opacity-50 transition-colors"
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

export default function WorkflowEditor() {
  const [activeTabId, setActiveTabId] = useState<EditorTabId>('validation');
  const [validationConfig, setValidationConfig] = useState<ValidationConfig>(DEFAULT_VALIDATION_CONFIG);
  const [workflowBlueprintConfig, setWorkflowBlueprintConfig] = useState<WorkflowBlueprintConfig>(DEFAULT_WORKFLOW_BLUEPRINT);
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
      const fetched = await getAdminConfig();
      setValidationConfig(fetched.validation);
      setWorkflowBlueprintConfig(fetched.workflowBlueprint ?? DEFAULT_WORKFLOW_BLUEPRINT);
    } catch {
      setConfigErrorMessage('Failed to load validation configuration. Using defaults.');
    } finally {
      setIsLoadingConfig(false);
    }
  };

  const fetchLegacyWorkflows = async () => {
    setIsLoadingWorkflows(true);
    try {
      const fetched = await getWorkflows();
      setLegacyWorkflows(fetched);
    } finally {
      setIsLoadingWorkflows(false);
    }
  };

  useEffect(() => {
    fetchValidationConfig();
  }, []);

  useEffect(() => {
    if (activeTabId === 'gap-analysis' && legacyWorkflows.length === 0) {
      fetchLegacyWorkflows();
    }
  }, [activeTabId]);

  const handleSaveValidation = async (config: ValidationConfig) => {
    setIsSavingConfig(true);
    setConfigErrorMessage(null);
    try {
      const saved = await saveValidationConfig(config);
      setValidationConfig(saved);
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
      const saved = await saveWorkflowBlueprintConfig(config);
      setWorkflowBlueprintConfig(saved);
      setWorkflowBuilderSaveMessage('Workflow blueprint saved successfully.');
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to save workflow blueprint.';
      setWorkflowBuilderErrorMessage(message);
    } finally {
      setIsSavingWorkflowBlueprint(false);
    }
  };

  const handleDeleteLegacyWorkflow = async (workflowId: string) => {
    await deleteWorkflow(workflowId);
    setLegacyWorkflows((prev) => prev.filter((w) => w.id !== workflowId));
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">Workflow Editor</h1>
        <p className="text-sm text-gray-400 mt-1">
          Configure AI validation keyword lists, workflow blueprint paths, and review the gap analysis system
        </p>
      </div>

      {configErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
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
          <div className="space-y-3">
            {[1, 2].map((i) => <div key={i} className="h-24 bg-gray-900 border border-gray-800 rounded-xl animate-pulse" />)}
          </div>
        ) : (
          <ValidationTab initialConfig={validationConfig} isSaving={isSavingConfig} onSave={handleSaveValidation} />
        )
      )}

      {activeTabId === 'gap-analysis' && (
        <div className="space-y-8">
          <GapAnalysisPanel initialConfig={validationConfig} />
          <div>
            <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-3">Legacy Workflow Definitions</h3>
            <LegacyWorkflowTable workflows={legacyWorkflows} isLoading={isLoadingWorkflows} onDelete={handleDeleteLegacyWorkflow} />
          </div>
        </div>
      )}

      {activeTabId === 'workflow-builder' && (
        isLoadingConfig ? (
          <div className="h-32 bg-gray-900 border border-gray-800 rounded-xl animate-pulse" />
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
