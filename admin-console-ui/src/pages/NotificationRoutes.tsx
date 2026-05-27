/**
 * NotificationRoutes — configure and test Discord webhook notification channels
 * 
 * Allows administrators to manage notification routes for Discord webhooks.
 * Supports creation, deletion, validation, and testing of webhook endpoints.
 */

import React, { useEffect, useState } from 'react';
import { createNotificationRoute, deleteNotificationRoute, getNotificationRoutes, testDiscordWebhook } from '../api/client';
import type { NotificationRoute } from '../types';

const DISCORD_WEBHOOK_PREFIX = 'https://discord.com/api/webhooks/';
const MAX_WEBHOOK_URL_DISPLAY_LENGTH = 40;

/**
 * Formats a date string into a human-readable relative time expression.
 * Returns "Never" if the date is null.
 */
function formatRelativeTime(dateString: string | null): string {
  if (!dateString) {
    return 'Never';
  }

  const date = new Date(dateString);
  const now = new Date();
  const secondsAgo = Math.floor((now.getTime() - date.getTime()) / 1000);

  if (secondsAgo < 60) {
    return 'Just now';
  }

  const minutesAgo = Math.floor(secondsAgo / 60);
  if (minutesAgo < 60) {
    return `${minutesAgo} minute${minutesAgo !== 1 ? 's' : ''} ago`;
  }

  const hoursAgo = Math.floor(minutesAgo / 60);
  if (hoursAgo < 24) {
    return `${hoursAgo} hour${hoursAgo !== 1 ? 's' : ''} ago`;
  }

  const daysAgo = Math.floor(hoursAgo / 24);
  if (daysAgo < 30) {
    return `${daysAgo} day${daysAgo !== 1 ? 's' : ''} ago`;
  }

  const monthsAgo = Math.floor(daysAgo / 30);
  return `${monthsAgo} month${monthsAgo !== 1 ? 's' : ''} ago`;
}

/**
 * Truncates a URL to a maximum display length, appending ellipsis if truncated.
 */
function truncateUrl(url: string): string {
  if (url.length <= MAX_WEBHOOK_URL_DISPLAY_LENGTH) {
    return url;
  }
  return url.substring(0, MAX_WEBHOOK_URL_DISPLAY_LENGTH) + '...';
}

/**
 * Validates that a webhook URL starts with the required Discord webhook prefix.
 */
function validateWebhookUrl(url: string): boolean {
  return url.trim().startsWith(DISCORD_WEBHOOK_PREFIX);
}

interface RouteFormProps {
  onSubmit: (name: string, webhookUrl: string) => Promise<void>;
  onCancel: () => void;
  isSubmitting: boolean;
}

/**
 * RouteForm — form component for creating new notification routes.
 * Validates webhook URL format and provides inline error feedback.
 */
function RouteForm({ onSubmit, onCancel, isSubmitting }: RouteFormProps) {
  const [name, setName] = useState('');
  const [webhookUrl, setWebhookUrl] = useState('');
  const [hasUrlError, setHasUrlError] = useState(false);
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);

  /**
   * Validates the webhook URL field and updates error state.
   */
  const handleUrlBlur = () => {
    if (webhookUrl.trim() && !validateWebhookUrl(webhookUrl)) {
      setHasUrlError(true);
    } else {
      setHasUrlError(false);
    }
  };

  /**
   * Handles form submission with validation.
   */
  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setHasTriedSubmit(true);

    if (!name.trim() || !webhookUrl.trim()) {
      return;
    }

    if (!validateWebhookUrl(webhookUrl)) {
      setHasUrlError(true);
      return;
    }

    await onSubmit(name.trim(), webhookUrl.trim());
    
    // Reset form on successful submission
    setName('');
    setWebhookUrl('');
    setHasUrlError(false);
    setHasTriedSubmit(false);
  };

  const isUrlInvalid = hasUrlError || (hasTriedSubmit && webhookUrl.trim() && !validateWebhookUrl(webhookUrl));

  return (
    <form onSubmit={handleSubmit} className="bg-gray-50 p-4 rounded-lg border border-gray-200 mb-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label htmlFor="route-name" className="block text-sm font-medium text-gray-700 mb-1">
            Name
          </label>
          <input
            id="route-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500"
            placeholder="Production Alerts"
            required
            disabled={isSubmitting}
          />
        </div>

        <div>
          <label htmlFor="webhook-url" className="block text-sm font-medium text-gray-700 mb-1">
            Webhook URL
          </label>
          <input
            id="webhook-url"
            type="text"
            value={webhookUrl}
            onChange={(e) => {
              setWebhookUrl(e.target.value);
              if (hasUrlError) setHasUrlError(false);
            }}
            onBlur={handleUrlBlur}
            className={`w-full px-3 py-2 border rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 ${
              isUrlInvalid ? 'border-red-300' : 'border-gray-300'
            }`}
            placeholder="https://discord.com/api/webhooks/..."
            required
            disabled={isSubmitting}
          />
          {isUrlInvalid && (
            <p className="mt-1 text-xs text-red-600">
              URL must start with {DISCORD_WEBHOOK_PREFIX}
            </p>
          )}
        </div>
      </div>

      <div className="flex justify-end gap-3 mt-4">
        <button
          type="button"
          onClick={onCancel}
          disabled={isSubmitting}
          className="px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-md hover:bg-gray-50 disabled:opacity-50"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={isSubmitting}
          className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-md hover:bg-blue-700 disabled:opacity-50"
        >
          {isSubmitting ? 'Creating...' : 'Create Route'}
        </button>
      </div>
    </form>
  );
}

interface TestResult {
  success: boolean;
  message: string;
}

interface RouteRowProps {
  route: NotificationRoute;
  onDelete: (id: string) => void;
  onTest: (id: string) => Promise<void>;
  testResult: TestResult | null;
  isTestingWebhook: boolean;
}

/**
 * RouteRow — table row component displaying a single notification route.
 * Includes status badge, test button, and delete functionality.
 */
function RouteRow({ route, onDelete, onTest, testResult, isTestingWebhook }: RouteRowProps) {
  /**
   * Handles delete action with confirmation dialog.
   */
  const handleDeleteClick = () => {
    if (window.confirm(`Are you sure you want to delete the route "${route.name}"?`)) {
      onDelete(route.id);
    }
  };

  /**
   * Handles test webhook action.
   */
  const handleTestClick = async () => {
    await onTest(route.id);
  };

  return (
    <tr className="border-b border-gray-200 hover:bg-gray-50">
      <td className="px-6 py-4 text-sm font-medium text-gray-900">
        {route.name}
      </td>
      <td className="px-6 py-4 text-sm font-mono text-gray-500" title={route.webhookUrl}>
        {truncateUrl(route.webhookUrl)}
      </td>
      <td className="px-6 py-4 text-sm">
        <span
          className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${
            route.isValid
              ? 'bg-green-100 text-green-800'
              : 'bg-red-100 text-red-800'
          }`}
        >
          {route.isValid ? 'Valid' : 'Invalid'}
        </span>
      </td>
      <td className="px-6 py-4 text-sm text-gray-500">
        {formatRelativeTime(route.lastNotificationAt)}
      </td>
      <td className="px-6 py-4 text-sm">
        <div className="flex items-center gap-2">
          <button
            onClick={handleTestClick}
            disabled={isTestingWebhook}
            className="text-blue-600 hover:text-blue-800 font-medium disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isTestingWebhook ? 'Testing...' : 'Test'}
          </button>
          <button
            onClick={handleDeleteClick}
            className="text-red-600 hover:text-red-800 font-medium"
          >
            Delete
          </button>
        </div>
        {testResult && (
          <p
            className={`mt-1 text-xs ${
              testResult.success ? 'text-green-600' : 'text-red-600'
            }`}
          >
            {testResult.message}
          </p>
        )}
      </td>
    </tr>
  );
}

/**
 * NotificationRoutes — main page component for managing Discord notification routes.
 * Provides interface for viewing, creating, testing, and deleting webhook routes.
 */
export default function NotificationRoutes() {
  const [routes, setRoutes] = useState<NotificationRoute[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasError, setHasError] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [isFormVisible, setIsFormVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [testingRouteId, setTestingRouteId] = useState<string | null>(null);
  const [testResultMap, setTestResultMap] = useState<Record<string, TestResult>>({});

  /**
   * Fetches the current list of notification routes from the API.
   */
  const fetchRouteList = async () => {
    try {
      setIsLoading(true);
      setHasError(false);
      const data = await getNotificationRoutes();
      setRoutes(data);
    } catch (error) {
      setHasError(true);
      setErrorMessage('Failed to load notification routes. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  /**
   * Handles creation of a new notification route.
   */
  const handleCreateRoute = async (name: string, webhookUrl: string) => {
    try {
      setIsSubmitting(true);
      const newRoute = await createNotificationRoute({ name, webhookUrl });
      setRoutes([...routes, newRoute]);
      setIsFormVisible(false);
    } catch (error) {
      alert('Failed to create notification route. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  /**
   * Handles deletion of an existing notification route.
   */
  const handleDeleteRoute = async (id: string) => {
    try {
      await deleteNotificationRoute(id);
      setRoutes(routes.filter((route) => route.id !== id));
      
      // Clear test result for deleted route
      const updatedTestResults = { ...testResultMap };
      delete updatedTestResults[id];
      setTestResultMap(updatedTestResults);
    } catch (error) {
      alert('Failed to delete notification route. Please try again.');
    }
  };

  /**
   * Handles testing of a webhook endpoint.
   */
  const handleTestWebhook = async (id: string) => {
    try {
      setTestingRouteId(id);
      
      // Clear previous test result for this route
      const updatedTestResults = { ...testResultMap };
      delete updatedTestResults[id];
      setTestResultMap(updatedTestResults);

      const result = await testDiscordWebhook(id);
      setTestResultMap({
        ...testResultMap,
        [id]: result,
      });
    } catch (error) {
      setTestResultMap({
        ...testResultMap,
        [id]: {
          success: false,
          message: 'Test failed. Please check the webhook URL.',
        },
      });
    } finally {
      setTestingRouteId(null);
    }
  };

  /**
   * Toggles the visibility of the route creation form.
   */
  const handleToggleForm = () => {
    setIsFormVisible(!isFormVisible);
  };

  /**
   * Handles cancellation of route creation.
   */
  const handleCancelForm = () => {
    setIsFormVisible(false);
  };

  useEffect(() => {
    fetchRouteList();
  }, []);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <p className="text-gray-600">Loading notification routes...</p>
      </div>
    );
  }

  if (hasError) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <p className="text-red-600 mb-4">{errorMessage}</p>
          <button
            onClick={fetchRouteList}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-md hover:bg-blue-700"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="mb-6">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Notification Routes</h1>
          <button
            onClick={handleToggleForm}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-md hover:bg-blue-700"
          >
            {isFormVisible ? 'Cancel' : 'Add Route'}
          </button>
        </div>
      </div>

      {isFormVisible && (
        <RouteForm
          onSubmit={handleCreateRoute}
          onCancel={handleCancelForm}
          isSubmitting={isSubmitting}
        />
      )}

      <div className="bg-white shadow-md rounded-lg overflow-hidden">
        <table className="min-w-full divide-y divide-gray-200">
          <thead className="bg-gray-50">
            <tr>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Name
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Webhook URL
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Status
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Last Sent
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Actions
              </th>
            </tr>
          </thead>
          <tbody className="bg-white divide-y divide-gray-200">
            {routes.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-6 py-8 text-center text-sm text-gray-500">
                  No notification routes configured. Click "Add Route" to create one.
                </td>
              </tr>
            ) : (
              routes.map((route) => (
                <RouteRow
                  key={route.id}
                  route={route}
                  onDelete={handleDeleteRoute}
                  onTest={handleTestWebhook}
                  testResult={testResultMap[route.id] || null}
                  isTestingWebhook={testingRouteId === route.id}
                />
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
