// WorkflowEditor — configure AI validation rules and keyword lists for ticket analysis.
// Replaced the old free-text textarea approach with structured keyword tag editors
// and numeric threshold fields that directly map to the validation engine config.

import React, { useEffect, useState } from 'react';
import { getAdminConfig, saveValidationConfig, getWorkflows, createWorkflow, deleteWorkflow } from '../api/client';
import type { ValidationConfig, Workflow } from '../types';
import TabBar from '../components/TabBar';
import TagListEditor from '../components/TagListEditor';

// ── Constants ───────────────────────────────────────────────────────────────

const EDITOR_TABS = [
  { id: 'validation', label: 'Validation Rules' },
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
  const [isLoadingConfig, setIsLoadingConfig] = useState(true);
  const [isSavingConfig, setIsSavingConfig] = useState(false);
  const [configErrorMessage, setConfigErrorMessage] = useState<string | null>(null);

  const [legacyWorkflows, setLegacyWorkflows] = useState<Workflow[]>([]);
  const [isLoadingWorkflows, setIsLoadingWorkflows] = useState(false);

  const fetchValidationConfig = async () => {
    setIsLoadingConfig(true);
    setConfigErrorMessage(null);
    try {
      const fetchedConfig = await getAdminConfig();
      setValidationConfig(fetchedConfig.validation);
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

  const handleDeleteLegacyWorkflow = async (workflowId: string) => {
    await deleteWorkflow(workflowId);
    setLegacyWorkflows((previous) => previous.filter((workflow) => workflow.id !== workflowId));
  };

  return (
    <div className="p-6 max-w-5xl">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Workflow Editor</h1>
        <p className="text-sm text-gray-600 mt-1">
          Configure AI validation keyword lists, thresholds, and review the gap analysis system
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
    </div>
  );
}
