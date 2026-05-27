// WatcherManager — manage source system integrations for ServiceNow and Jira ticket monitoring
// This component provides a centralized interface to configure, test, and monitor external system watchers
// that poll for new tickets and issues to be ingested into the DBAI system.

import React, { useEffect, useState } from 'react';
import { createWatcher, deleteWatcher, getWatchers, testWatcherConnection } from '../api/client';
import type { Watcher } from '../types';

const SOURCE_TYPES = ['ServiceNow', 'Jira'] as const;

const SOURCE_TYPE_BADGE_CLASS: Record<Watcher['sourceType'], string> = {
  ServiceNow: 'bg-blue-100 text-blue-800',
  Jira: 'bg-indigo-100 text-indigo-800',
};

const ACTIVE_BADGE_CLASS = 'bg-green-100 text-green-800';
const INACTIVE_BADGE_CLASS = 'bg-gray-100 text-gray-600';

interface ConfigPair {
  key: string;
  value: string;
}

interface TestResult {
  success: boolean;
  message: string;
}

/**
 * Format a date string into a human-readable relative time
 * @param dateString ISO date string or null
 * @returns Formatted relative time like "2 hours ago" or "Never"
 */
function formatRelativeTime(dateString: string | null): string {
  if (!dateString) {
    return 'Never';
  }

  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSecs = Math.floor(diffMs / 1000);
  const diffMins = Math.floor(diffSecs / 60);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffDays > 0) {
    return `${diffDays} day${diffDays > 1 ? 's' : ''} ago`;
  }
  if (diffHours > 0) {
    return `${diffHours} hour${diffHours > 1 ? 's' : ''} ago`;
  }
  if (diffMins > 0) {
    return `${diffMins} minute${diffMins > 1 ? 's' : ''} ago`;
  }
  return 'Just now';
}

interface WatcherFormProps {
  onSubmit: (name: string, sourceType: Watcher['sourceType'], config: Record<string, string>) => Promise<void>;
  onCancel: () => void;
  isSubmitting: boolean;
}

/**
 * Form component for creating new watchers with dynamic configuration key-value pairs
 */
function WatcherForm({ onSubmit, onCancel, isSubmitting }: WatcherFormProps) {
  const [watcherName, setWatcherName] = useState('');
  const [sourceType, setSourceType] = useState<Watcher['sourceType']>('ServiceNow');
  const [configPairs, setConfigPairs] = useState<ConfigPair[]>([{ key: '', value: '' }]);

  /**
   * Add a new empty configuration key-value pair row
   */
  const addConfigPair = () => {
    setConfigPairs([...configPairs, { key: '', value: '' }]);
  };

  /**
   * Update a specific configuration pair at the given index
   */
  const updateConfigPair = (index: number, field: 'key' | 'value', newValue: string) => {
    const updatedPairs = [...configPairs];
    updatedPairs[index][field] = newValue;
    setConfigPairs(updatedPairs);
  };

  /**
   * Remove a configuration pair at the given index
   */
  const removeConfigPair = (index: number) => {
    if (configPairs.length > 1) {
      setConfigPairs(configPairs.filter((_, pairIndex) => pairIndex !== index));
    }
  };

  /**
   * Handle form submission by converting config pairs to object and calling parent handler
   */
  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();

    // Convert config pairs array to object, filtering out empty keys
    const configObject: Record<string, string> = {};
    configPairs.forEach(pair => {
      if (pair.key.trim()) {
        configObject[pair.key.trim()] = pair.value;
      }
    });

    await onSubmit(watcherName, sourceType, configObject);

    // Reset form
    setWatcherName('');
    setSourceType('ServiceNow');
    setConfigPairs([{ key: '', value: '' }]);
  };

  return (
    <form onSubmit={handleSubmit} className="bg-gray-50 p-6 rounded-lg border border-gray-200 mb-6">
      <h3 className="text-lg font-semibold text-gray-900 mb-4">Add New Watcher</h3>

      <div className="space-y-4">
        {/* Name field */}
        <div>
          <label htmlFor="watcher-name" className="block text-sm font-medium text-gray-700 mb-1">
            Name
          </label>
          <input
            id="watcher-name"
            type="text"
            value={watcherName}
            onChange={(e) => setWatcherName(e.target.value)}
            className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
            placeholder="e.g., Production ServiceNow"
            required
            disabled={isSubmitting}
          />
        </div>

        {/* Source Type field */}
        <div>
          <label htmlFor="source-type" className="block text-sm font-medium text-gray-700 mb-1">
            Source Type
          </label>
          <select
            id="source-type"
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as Watcher['sourceType'])}
            className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
            disabled={isSubmitting}
          >
            {SOURCE_TYPES.map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </select>
        </div>

        {/* Configuration pairs */}
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">Configuration</label>
          <div className="space-y-2">
            {configPairs.map((pair, index) => (
              <div key={index} className="flex gap-2">
                <input
                  type="text"
                  value={pair.key}
                  onChange={(e) => updateConfigPair(index, 'key', e.target.value)}
                  className="flex-1 px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Key (e.g., apiUrl)"
                  disabled={isSubmitting}
                />
                <input
                  type="text"
                  value={pair.value}
                  onChange={(e) => updateConfigPair(index, 'value', e.target.value)}
                  className="flex-1 px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Value"
                  disabled={isSubmitting}
                />
                {configPairs.length > 1 && (
                  <button
                    type="button"
                    onClick={() => removeConfigPair(index)}
                    className="px-3 py-2 text-red-600 hover:text-red-800 disabled:opacity-50"
                    disabled={isSubmitting}
                  >
                    Remove
                  </button>
                )}
              </div>
            ))}
          </div>
          <button
            type="button"
            onClick={addConfigPair}
            className="mt-2 text-sm text-blue-600 hover:text-blue-800 font-medium disabled:opacity-50"
            disabled={isSubmitting}
          >
            + Add Config
          </button>
        </div>
      </div>

      {/* Form actions */}
      <div className="flex gap-3 mt-6">
        <button
          type="submit"
          disabled={isSubmitting || !watcherName.trim()}
          className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSubmitting ? 'Creating...' : 'Create Watcher'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          className="bg-gray-200 text-gray-700 px-4 py-2 rounded-md text-sm font-medium hover:bg-gray-300 disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

interface WatcherRowProps {
  watcher: Watcher;
  onDelete: (id: string) => void;
  onTest: (id: string) => void;
  testResult: TestResult | undefined;
  isTestingConnection: boolean;
}

/**
 * Table row component displaying a single watcher with inline test results and action buttons
 */
function WatcherRow({ watcher, onDelete, onTest, testResult, isTestingConnection }: WatcherRowProps) {
  /**
   * Handle delete with confirmation dialog
   */
  const handleDelete = () => {
    if (window.confirm(`Are you sure you want to delete watcher "${watcher.name}"?`)) {
      onDelete(watcher.id);
    }
  };

  return (
    <tr className="border-b border-gray-200 hover:bg-gray-50">
      <td className="px-6 py-4 text-sm text-gray-900">{watcher.name}</td>
      <td className="px-6 py-4">
        <span className={`inline-block px-2 py-1 text-xs font-medium rounded ${SOURCE_TYPE_BADGE_CLASS[watcher.sourceType]}`}>
          {watcher.sourceType}
        </span>
      </td>
      <td className="px-6 py-4">
        <span className={`inline-block px-2 py-1 text-xs font-medium rounded ${watcher.isActive ? ACTIVE_BADGE_CLASS : INACTIVE_BADGE_CLASS}`}>
          {watcher.isActive ? 'Active' : 'Inactive'}
        </span>
      </td>
      <td className="px-6 py-4 text-sm text-gray-600">{formatRelativeTime(watcher.lastSyncAt)}</td>
      <td className="px-6 py-4">
        <div className="flex flex-col gap-2">
          <div className="flex gap-2">
            <button
              onClick={() => onTest(watcher.id)}
              disabled={isTestingConnection}
              className="text-xs bg-gray-100 text-gray-700 px-3 py-1 rounded-md hover:bg-gray-200 disabled:opacity-50"
            >
              {isTestingConnection ? 'Testing...' : 'Test Connection'}
            </button>
            <button
              onClick={handleDelete}
              className="text-xs bg-red-100 text-red-800 px-3 py-1 rounded-md hover:bg-red-200"
            >
              Delete
            </button>
          </div>
          {testResult && (
            <div className={`text-xs px-2 py-1 rounded ${testResult.success ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
              {testResult.message}
            </div>
          )}
        </div>
      </td>
    </tr>
  );
}

/**
 * Main component for managing source system watchers (ServiceNow, Jira)
 * Provides CRUD operations and connection testing for external ticket system integrations
 */
export default function WatcherManager() {
  const [watchers, setWatchers] = useState<Watcher[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isFormVisible, setIsFormVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [testResultMap, setTestResultMap] = useState<Record<string, TestResult>>({});
  const [testingWatcherId, setTestingWatcherId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  /**
   * Fetch the list of all watchers from the API
   */
  const fetchWatcherList = async () => {
    try {
      setIsLoading(true);
      setErrorMessage(null);
      const fetchedWatchers = await getWatchers();
      setWatchers(fetchedWatchers);
    } catch (error) {
      setErrorMessage('Failed to load watchers. Please try again.');
      console.error('Error fetching watchers:', error);
    } finally {
      setIsLoading(false);
    }
  };

  /**
   * Create a new watcher with the provided configuration
   */
  const handleCreateWatcher = async (
    name: string,
    sourceType: Watcher['sourceType'],
    config: Record<string, string>
  ) => {
    try {
      setIsSubmitting(true);
      setErrorMessage(null);

      // isActive is set server-side on creation; omit from payload
      const newWatcher = await createWatcher({
        name,
        sourceType,
        config,
      });

      setWatchers([...watchers, newWatcher]);
      setIsFormVisible(false);
    } catch (error) {
      setErrorMessage('Failed to create watcher. Please try again.');
      console.error('Error creating watcher:', error);
      throw error;
    } finally {
      setIsSubmitting(false);
    }
  };

  /**
   * Delete a watcher by ID and refresh the list
   */
  const handleDeleteWatcher = async (watcherId: string) => {
    try {
      setErrorMessage(null);
      await deleteWatcher(watcherId);
      setWatchers(watchers.filter((watcher) => watcher.id !== watcherId));
      // Clear test result for deleted watcher
      const updatedResults = { ...testResultMap };
      delete updatedResults[watcherId];
      setTestResultMap(updatedResults);
    } catch (error) {
      setErrorMessage('Failed to delete watcher. Please try again.');
      console.error('Error deleting watcher:', error);
    }
  };

  /**
   * Test the connection for a specific watcher and display the result inline
   */
  const handleTestConnection = async (watcherId: string) => {
    try {
      setTestingWatcherId(watcherId);
      setErrorMessage(null);

      const result = await testWatcherConnection(watcherId);

      setTestResultMap({
        ...testResultMap,
        [watcherId]: result,
      });
    } catch (error) {
      setTestResultMap({
        ...testResultMap,
        [watcherId]: {
          success: false,
          message: 'Connection test failed due to network error',
        },
      });
      console.error('Error testing connection:', error);
    } finally {
      setTestingWatcherId(null);
    }
  };

  /**
   * Cancel form and hide it
   */
  const handleCancelForm = () => {
    setIsFormVisible(false);
  };

  // Load watchers on component mount
  useEffect(() => {
    fetchWatcherList();
  }, []);

  return (
    <div className="p-6">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Watcher Management</h1>
        <p className="text-sm text-gray-600 mt-1">
          Configure and monitor external system integrations for ticket ingestion
        </p>
      </div>

      {errorMessage && (
        <div className="mb-4 bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm">
          {errorMessage}
        </div>
      )}

      {!isFormVisible && (
        <button
          onClick={() => setIsFormVisible(true)}
          className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700 mb-6"
        >
          Add Watcher
        </button>
      )}

      {isFormVisible && (
        <WatcherForm
          onSubmit={handleCreateWatcher}
          onCancel={handleCancelForm}
          isSubmitting={isSubmitting}
        />
      )}

      {isLoading ? (
        <div className="text-center py-12 text-gray-600">Loading watchers...</div>
      ) : watchers.length === 0 ? (
        <div className="text-center py-12 text-gray-500">
          No watchers configured. Click "Add Watcher" to create one.
        </div>
      ) : (
        <div className="bg-white border border-gray-200 rounded-lg overflow-hidden">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Name
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Source Type
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Status
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Last Sync
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="bg-white">
              {watchers.map((watcher) => (
                <WatcherRow
                  key={watcher.id}
                  watcher={watcher}
                  onDelete={handleDeleteWatcher}
                  onTest={handleTestConnection}
                  testResult={testResultMap[watcher.id]}
                  isTestingConnection={testingWatcherId === watcher.id}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
