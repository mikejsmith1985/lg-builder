// WorkflowEditor — manage workflow definitions including validation rules and gap questions
// This component provides a complete CRUD interface for configuring business workflows
// with their associated validation rules and gap analysis questions.

import React, { useEffect, useState } from 'react';
import { createWorkflow, deleteWorkflow, getWorkflows } from '../api/client';
import type { Workflow } from '../types';

const EMPTY_FORM_VALUES = { name: '', validationRules: '', gapQuestions: '' };
const DELETE_CONFIRMATION_MESSAGE = 'Are you sure you want to delete this workflow? This action cannot be undone.';

/**
 * formatDate — convert ISO date string to human-readable format
 * @param dateString - ISO 8601 date string from the API
 * @returns Formatted date string (e.g., "Jan 15, 2024")
 */
function formatDate(dateString: string): string {
  const date = new Date(dateString);
  return date.toLocaleDateString('en-US', { 
    year: 'numeric', 
    month: 'short', 
    day: 'numeric' 
  });
}

/**
 * parseTextareaLines — split textarea content into array of non-empty trimmed strings
 * @param textareaValue - Raw textarea string with newline-separated values
 * @returns Array of trimmed, non-empty strings
 */
function parseTextareaLines(textareaValue: string): string[] {
  return textareaValue
    .split('\n')
    .map(line => line.trim())
    .filter(line => line.length > 0);
}

interface WorkflowFormProps {
  onSubmit: (formData: { name: string; validationRules: string[]; gapQuestions: string[] }) => Promise<void>;
  onCancel: () => void;
  isSubmitting: boolean;
}

/**
 * WorkflowForm — form for creating a new workflow definition
 * Collects workflow name, validation rules (one per line), and gap questions (one per line).
 * Validates that name is required before allowing submission.
 */
function WorkflowForm({ onSubmit, onCancel, isSubmitting }: WorkflowFormProps) {
  const [formValues, setFormValues] = useState(EMPTY_FORM_VALUES);

  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    const { name, value } = event.target;
    setFormValues(prev => ({ ...prev, [name]: value }));
  };

  const handleFormSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    
    if (!formValues.name.trim()) {
      return;
    }

    const parsedData = {
      name: formValues.name.trim(),
      validationRules: parseTextareaLines(formValues.validationRules),
      gapQuestions: parseTextareaLines(formValues.gapQuestions),
    };

    await onSubmit(parsedData);
    setFormValues(EMPTY_FORM_VALUES);
  };

  const isNameEmpty = !formValues.name.trim();

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6 mb-6">
      <h2 className="text-lg font-semibold text-gray-900 mb-4">Add New Workflow</h2>
      <form onSubmit={handleFormSubmit}>
        <div className="space-y-4">
          <div>
            <label htmlFor="name" className="block text-sm font-medium text-gray-700 mb-1">
              Workflow Name <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              id="name"
              name="name"
              value={formValues.name}
              onChange={handleInputChange}
              disabled={isSubmitting}
              required
              className="block w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="Enter workflow name"
            />
          </div>

          <div>
            <label htmlFor="validationRules" className="block text-sm font-medium text-gray-700 mb-1">
              Validation Rules
            </label>
            <textarea
              id="validationRules"
              name="validationRules"
              value={formValues.validationRules}
              onChange={handleInputChange}
              disabled={isSubmitting}
              rows={4}
              className="block w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="Enter one validation rule per line"
            />
            <p className="mt-1 text-xs text-gray-500">One rule per line</p>
          </div>

          <div>
            <label htmlFor="gapQuestions" className="block text-sm font-medium text-gray-700 mb-1">
              Gap Questions
            </label>
            <textarea
              id="gapQuestions"
              name="gapQuestions"
              value={formValues.gapQuestions}
              onChange={handleInputChange}
              disabled={isSubmitting}
              rows={4}
              className="block w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="Enter one gap question per line"
            />
            <p className="mt-1 text-xs text-gray-500">One question per line</p>
          </div>
        </div>

        <div className="flex gap-3 mt-6">
          <button
            type="submit"
            disabled={isSubmitting || isNameEmpty}
            className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isSubmitting ? 'Creating...' : 'Create Workflow'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className="bg-gray-100 text-gray-700 px-4 py-2 rounded-md text-sm font-medium hover:bg-gray-200 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

interface WorkflowTableProps {
  workflows: Workflow[];
  onDelete: (workflowId: string) => Promise<void>;
}

/**
 * WorkflowTable — table displaying all configured workflows
 * Shows workflow name, counts of validation rules and gap questions, creation date,
 * and a delete action button for each workflow.
 */
function WorkflowTable({ workflows, onDelete }: WorkflowTableProps) {
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDeleteClick = async (workflow: Workflow) => {
    const isConfirmed = window.confirm(DELETE_CONFIRMATION_MESSAGE);
    
    if (!isConfirmed) {
      return;
    }

    setDeletingId(workflow.id);
    try {
      await onDelete(workflow.id);
    } finally {
      setDeletingId(null);
    }
  };

  if (workflows.length === 0) {
    return (
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-12 text-center">
        <p className="text-gray-500 text-sm">No workflows configured yet</p>
        <p className="text-gray-400 text-xs mt-1">Click "Add Workflow" to create your first workflow</p>
      </div>
    );
  }

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
      <table className="w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Name
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Validation Rules
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Gap Questions
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Created Date
            </th>
            <th className="px-6 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">
              Actions
            </th>
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {workflows.map((workflow) => {
            const isDeletingThisRow = deletingId === workflow.id;
            
            return (
              <tr key={workflow.id} className={isDeletingThisRow ? 'opacity-50' : ''}>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                  {workflow.name}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                  {workflow.validationRules.length}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                  {workflow.gapQuestions.length}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                  {formatDate(workflow.createdAt)}
                </td>
                <td className="px-6 py-4 whitespace-nowrap text-right text-sm">
                  <button
                    onClick={() => handleDeleteClick(workflow)}
                    disabled={isDeletingThisRow}
                    className="text-xs bg-red-100 text-red-800 px-3 py-1 rounded-md hover:bg-red-200 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {isDeletingThisRow ? 'Deleting...' : 'Delete'}
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * WorkflowEditor — full CRUD interface for workflow definitions
 * Provides listing, creation, and deletion of workflows with their validation rules
 * and gap questions. Manages loading states, error handling, and empty states.
 */
export default function WorkflowEditor() {
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isFormVisible, setIsFormVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const fetchWorkflows = async () => {
    setIsLoading(true);
    setErrorMessage(null);
    
    try {
      const fetchedWorkflows = await getWorkflows();
      setWorkflows(fetchedWorkflows);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to load workflows';
      setErrorMessage(message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleCreateWorkflow = async (formData: { 
    name: string; 
    validationRules: string[]; 
    gapQuestions: string[] 
  }) => {
    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      await createWorkflow(formData);
      setIsFormVisible(false);
      await fetchWorkflows();
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to create workflow';
      setErrorMessage(message);
      throw error;
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteWorkflow = async (workflowId: string) => {
    setErrorMessage(null);

    try {
      await deleteWorkflow(workflowId);
      await fetchWorkflows();
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to delete workflow';
      setErrorMessage(message);
      throw error;
    }
  };

  const handleToggleForm = () => {
    setIsFormVisible(prev => !prev);
    setErrorMessage(null);
  };

  const handleCancelForm = () => {
    setIsFormVisible(false);
    setErrorMessage(null);
  };

  useEffect(() => {
    fetchWorkflows();
  }, []);

  return (
    <div className="max-w-6xl mx-auto">
      <div className="flex justify-between items-center mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Workflow Editor</h1>
          <p className="text-sm text-gray-500 mt-1">
            Configure workflow definitions, validation rules, and gap analysis questions
          </p>
        </div>
        <button
          onClick={handleToggleForm}
          className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700"
        >
          {isFormVisible ? 'Hide Form' : 'Add Workflow'}
        </button>
      </div>

      {errorMessage && (
        <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md mb-6">
          <p className="text-sm font-medium">Error</p>
          <p className="text-sm mt-1">{errorMessage}</p>
        </div>
      )}

      {isFormVisible && (
        <WorkflowForm
          onSubmit={handleCreateWorkflow}
          onCancel={handleCancelForm}
          isSubmitting={isSubmitting}
        />
      )}

      {isLoading ? (
        <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-12 text-center">
          <div className="inline-block animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
          <p className="text-gray-500 text-sm mt-3">Loading workflows...</p>
        </div>
      ) : (
        <WorkflowTable workflows={workflows} onDelete={handleDeleteWorkflow} />
      )}
    </div>
  );
}
