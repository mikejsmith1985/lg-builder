// NotificationRoutes — manage notification channels for workflow event alerts.
// Supports Discord, Microsoft Teams, Slack, and Webex webhooks with per-event toggles.

import React, { useEffect, useState } from 'react';
import {
  getAdminConfig,
  addNotificationChannel,
  deleteNotificationChannel,
  testNotificationChannel,
} from '../api/client';
import type { NotificationChannel, NotificationPlatform } from '../types';

// ── Constants ───────────────────────────────────────────────────────────────

const NOTIFICATION_PLATFORMS: { value: NotificationPlatform; label: string; hint: string }[] = [
  {
    value: 'discord',
    label: 'Discord',
    hint: 'In Discord: Server Settings → Integrations → Webhooks → New Webhook',
  },
  {
    value: 'teams',
    label: 'Microsoft Teams',
    hint: 'In Teams: Channel → ··· → Connectors → Incoming Webhook → Configure',
  },
  {
    value: 'slack',
    label: 'Slack',
    hint: 'In Slack: Your App → Incoming Webhooks → Add New Webhook to Workspace',
  },
  {
    value: 'webex',
    label: 'Webex',
    hint: 'At developer.webex.com: My Apps → Create a New App → Incoming Webhook',
  },
];

const PLATFORM_BADGE_CLASS: Record<NotificationPlatform, string> = {
  discord: 'bg-indigo-100 text-indigo-800',
  teams: 'bg-blue-100 text-blue-800',
  slack: 'bg-green-100 text-green-800',
  webex: 'bg-orange-100 text-orange-800',
};

const DEFAULT_NEW_CHANNEL: NotificationChannel = {
  channelName: '',
  platform: 'discord',
  webhookUrl: '',
  isEnabled: true,
  notifyOnStop: true,
  notifyOnComplete: false,
  notifyOnError: true,
};

const HTTPS_URL_PREFIX = 'https://';

// ── Helpers ─────────────────────────────────────────────────────────────────

/** Returns the human-readable label for a notification platform */
function getPlatformLabel(platform: NotificationPlatform): string {
  return NOTIFICATION_PLATFORMS.find((p) => p.value === platform)?.label ?? platform;
}

/** Returns the webhook setup hint for a notification platform */
function getPlatformHint(platform: NotificationPlatform): string {
  return NOTIFICATION_PLATFORMS.find((p) => p.value === platform)?.hint ?? '';
}

/** Validates that a URL starts with https:// */
function validateWebhookUrl(url: string): boolean {
  return url.trim().startsWith(HTTPS_URL_PREFIX) && url.trim().length > HTTPS_URL_PREFIX.length;
}

// ── Channel card ────────────────────────────────────────────────────────────

interface ChannelCardProps {
  channel: NotificationChannel;
  onDelete: (channelName: string) => Promise<void>;
  onTest: (channelName: string) => Promise<void>;
  testResult: { success: boolean; message: string } | null;
  isTestingThisChannel: boolean;
}

/**
 * ChannelCard — displays a single configured notification channel with its
 * platform badge, event toggles (read-only), test button, and delete button.
 */
function ChannelCard({
  channel,
  onDelete,
  onTest,
  testResult,
  isTestingThisChannel,
}: ChannelCardProps) {
  const [isDeleting, setIsDeleting] = useState(false);

  const handleDeleteClick = async () => {
    if (!window.confirm(`Delete channel "${channel.channelName}"? This cannot be undone.`)) {
      return;
    }
    setIsDeleting(true);
    try {
      await onDelete(channel.channelName);
    } finally {
      setIsDeleting(false);
    }
  };

  const handleTestClick = async () => {
    await onTest(channel.channelName);
  };

  return (
    <div className="bg-white border border-gray-200 rounded-lg p-4">
      <div className="flex items-start justify-between mb-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-900">{channel.channelName}</h3>
          <span className={`inline-block mt-1 px-2 py-0.5 text-xs font-medium rounded-full ${PLATFORM_BADGE_CLASS[channel.platform]}`}>
            {getPlatformLabel(channel.platform)}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {!channel.isEnabled && (
            <span className="px-2 py-0.5 text-xs font-medium bg-gray-100 text-gray-500 rounded-full">
              Disabled
            </span>
          )}
        </div>
      </div>

      <p className="text-xs font-mono text-gray-400 truncate mb-3" title={channel.webhookUrl}>
        {channel.webhookUrl}
      </p>

      {/* Event toggles (read-only display) */}
      <div className="flex gap-3 mb-4">
        <EventBadge label="On Stop" isActive={channel.notifyOnStop} />
        <EventBadge label="On Complete" isActive={channel.notifyOnComplete} />
        <EventBadge label="On Error" isActive={channel.notifyOnError} />
      </div>

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={handleTestClick}
          disabled={isTestingThisChannel || isDeleting}
          className="text-xs bg-gray-100 text-gray-700 px-3 py-1.5 rounded-md hover:bg-gray-200 disabled:opacity-50"
        >
          {isTestingThisChannel ? 'Sending...' : 'Send Test'}
        </button>
        <button
          type="button"
          onClick={handleDeleteClick}
          disabled={isDeleting || isTestingThisChannel}
          className="text-xs bg-red-50 text-red-700 px-3 py-1.5 rounded-md hover:bg-red-100 disabled:opacity-50"
        >
          {isDeleting ? 'Deleting...' : 'Delete'}
        </button>
        {testResult && (
          <span className={`text-xs font-medium ${testResult.success ? 'text-green-700' : 'text-red-700'}`}>
            {testResult.success ? '✓' : '✗'} {testResult.message}
          </span>
        )}
      </div>
    </div>
  );
}

interface EventBadgeProps {
  label: string;
  isActive: boolean;
}

/** EventBadge — small colored indicator showing whether a notification event is enabled */
function EventBadge({ label, isActive }: EventBadgeProps) {
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
      isActive ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-400'
    }`}>
      {label}
    </span>
  );
}

// ── Add Channel form ────────────────────────────────────────────────────────

interface AddChannelFormProps {
  onSubmit: (channel: NotificationChannel) => Promise<void>;
  onCancel: () => void;
  isSubmitting: boolean;
}

/**
 * AddChannelForm — form for adding a new notification channel.
 * Includes platform picker, webhook URL validation, and per-event toggles.
 */
function AddChannelForm({ onSubmit, onCancel, isSubmitting }: AddChannelFormProps) {
  const [formValues, setFormValues] = useState<NotificationChannel>({ ...DEFAULT_NEW_CHANNEL });
  const [hasSubmitAttempted, setHasSubmitAttempted] = useState(false);

  const isUrlInvalid =
    hasSubmitAttempted && formValues.webhookUrl.trim() && !validateWebhookUrl(formValues.webhookUrl);
  const selectedPlatformHint = getPlatformHint(formValues.platform);

  const handleFieldChange = <Key extends keyof NotificationChannel>(
    field: Key,
    value: NotificationChannel[Key]
  ) => {
    setFormValues((previous) => ({ ...previous, [field]: value }));
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setHasSubmitAttempted(true);

    if (!formValues.channelName.trim() || !validateWebhookUrl(formValues.webhookUrl)) {
      return;
    }

    await onSubmit(formValues);
    setFormValues({ ...DEFAULT_NEW_CHANNEL });
    setHasSubmitAttempted(false);
  };

  return (
    <div className="bg-gray-50 border border-gray-200 rounded-lg p-6">
      <h3 className="text-base font-semibold text-gray-900 mb-5">Add Notification Channel</h3>
      <form onSubmit={handleSubmit} className="space-y-5">
        {/* Platform + Name row */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="channel-platform" className="block text-sm font-medium text-gray-700 mb-1">
              Platform <span className="text-red-500">*</span>
            </label>
            <select
              id="channel-platform"
              value={formValues.platform}
              onChange={(e) => handleFieldChange('platform', e.target.value as NotificationPlatform)}
              disabled={isSubmitting}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {NOTIFICATION_PLATFORMS.map((platform) => (
                <option key={platform.value} value={platform.value}>
                  {platform.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="channel-name" className="block text-sm font-medium text-gray-700 mb-1">
              Channel Name <span className="text-red-500">*</span>
            </label>
            <input
              id="channel-name"
              type="text"
              value={formValues.channelName}
              onChange={(e) => handleFieldChange('channelName', e.target.value)}
              required
              disabled={isSubmitting}
              placeholder="Engineering Alerts"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>

        {/* Webhook URL */}
        <div>
          <label htmlFor="channel-webhook-url" className="block text-sm font-medium text-gray-700 mb-1">
            Webhook URL <span className="text-red-500">*</span>
          </label>
          <input
            id="channel-webhook-url"
            type="url"
            value={formValues.webhookUrl}
            onChange={(e) => handleFieldChange('webhookUrl', e.target.value)}
            required
            disabled={isSubmitting}
            placeholder="https://..."
            className={`w-full px-3 py-2 border rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 ${
              isUrlInvalid ? 'border-red-300' : 'border-gray-300'
            }`}
          />
          {isUrlInvalid && (
            <p className="mt-1 text-xs text-red-600">Webhook URL must start with https://</p>
          )}
          {selectedPlatformHint && (
            <p className="mt-1 text-xs text-gray-500">💡 {selectedPlatformHint}</p>
          )}
        </div>

        {/* Notification event toggles */}
        <fieldset>
          <legend className="text-sm font-medium text-gray-700 mb-2">Notify on Events</legend>
          <div className="flex flex-wrap gap-5">
            <CheckboxField
              id="notify-on-stop"
              label="Workflow Stopped (human review needed)"
              isChecked={formValues.notifyOnStop}
              onChange={(isChecked) => handleFieldChange('notifyOnStop', isChecked)}
              isDisabled={isSubmitting}
            />
            <CheckboxField
              id="notify-on-complete"
              label="Workflow Completed"
              isChecked={formValues.notifyOnComplete}
              onChange={(isChecked) => handleFieldChange('notifyOnComplete', isChecked)}
              isDisabled={isSubmitting}
            />
            <CheckboxField
              id="notify-on-error"
              label="Workflow Error"
              isChecked={formValues.notifyOnError}
              onChange={(isChecked) => handleFieldChange('notifyOnError', isChecked)}
              isDisabled={isSubmitting}
            />
          </div>
        </fieldset>

        {/* Enabled toggle */}
        <CheckboxField
          id="channel-is-enabled"
          label="Enable this channel immediately"
          isChecked={formValues.isEnabled}
          onChange={(isChecked) => handleFieldChange('isEnabled', isChecked)}
          isDisabled={isSubmitting}
        />

        {/* Actions */}
        <div className="flex gap-3 pt-1">
          <button
            type="submit"
            disabled={isSubmitting}
            className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            {isSubmitting ? 'Adding...' : 'Add Channel'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className="bg-white text-gray-700 border border-gray-300 px-5 py-2 rounded-md text-sm font-medium hover:bg-gray-50 disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

interface CheckboxFieldProps {
  id: string;
  label: string;
  isChecked: boolean;
  onChange: (isChecked: boolean) => void;
  isDisabled?: boolean;
}

/** CheckboxField — labelled checkbox used for event toggle fields in the add-channel form */
function CheckboxField({ id, label, isChecked, onChange, isDisabled = false }: CheckboxFieldProps) {
  return (
    <label htmlFor={id} className="flex items-center gap-2 cursor-pointer">
      <input
        id={id}
        type="checkbox"
        checked={isChecked}
        onChange={(e) => onChange(e.target.checked)}
        disabled={isDisabled}
        className="h-4 w-4 text-blue-600 border-gray-300 rounded"
      />
      <span className="text-sm text-gray-700">{label}</span>
    </label>
  );
}

// ── Main page component ─────────────────────────────────────────────────────

/**
 * NotificationRoutes — manage webhook notification channels for workflow events.
 * Supports Discord, Teams, Slack, and Webex with per-event enable toggles.
 */
export default function NotificationRoutes() {
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadErrorMessage, setLoadErrorMessage] = useState<string | null>(null);
  const [isFormVisible, setIsFormVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitErrorMessage, setSubmitErrorMessage] = useState<string | null>(null);
  const [testResultMap, setTestResultMap] = useState<
    Record<string, { success: boolean; message: string }>
  >({});
  const [testingChannelName, setTestingChannelName] = useState<string | null>(null);

  const fetchChannels = async () => {
    setIsLoading(true);
    setLoadErrorMessage(null);
    try {
      const fetchedConfig = await getAdminConfig();
      setChannels(fetchedConfig.notificationChannels);
    } catch {
      setLoadErrorMessage('Failed to load notification channels. Please check the server is running.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchChannels();
  }, []);

  const handleAddChannel = async (channel: NotificationChannel) => {
    setIsSubmitting(true);
    setSubmitErrorMessage(null);
    try {
      const savedChannel = await addNotificationChannel(channel);
      setChannels((previous) => [...previous, savedChannel]);
      setIsFormVisible(false);
    } catch {
      setSubmitErrorMessage('Failed to add notification channel. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteChannel = async (channelName: string) => {
    try {
      await deleteNotificationChannel(channelName);
      setChannels((previous) => previous.filter((channel) => channel.channelName !== channelName));
      // Clear test result for deleted channel
      setTestResultMap((previous) => {
        const updated = { ...previous };
        delete updated[channelName];
        return updated;
      });
    } catch {
      alert(`Failed to delete channel "${channelName}". Please try again.`);
    }
  };

  const handleTestChannel = async (channelName: string) => {
    setTestingChannelName(channelName);
    try {
      const result = await testNotificationChannel(channelName);
      setTestResultMap((previous) => ({ ...previous, [channelName]: result }));
    } catch {
      setTestResultMap((previous) => ({
        ...previous,
        [channelName]: { success: false, message: 'Test failed — check webhook URL.' },
      }));
    } finally {
      setTestingChannelName(null);
    }
  };

  if (isLoading) {
    return <div className="p-6 text-center py-16 text-gray-600">Loading notification channels...</div>;
  }

  if (loadErrorMessage) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm mb-4">
          {loadErrorMessage}
        </div>
        <button
          onClick={fetchChannels}
          className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="p-6 max-w-4xl">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Notification Channels</h1>
          <p className="text-sm text-gray-600 mt-1">
            Send webhook alerts to Discord, Teams, Slack, or Webex when workflows stop, complete, or error
          </p>
        </div>
        {!isFormVisible && (
          <button
            onClick={() => setIsFormVisible(true)}
            className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700"
          >
            Add Channel
          </button>
        )}
      </div>

      {submitErrorMessage && (
        <div className="mb-4 bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm">
          {submitErrorMessage}
        </div>
      )}

      {isFormVisible && (
        <div className="mb-6">
          <AddChannelForm
            onSubmit={handleAddChannel}
            onCancel={() => setIsFormVisible(false)}
            isSubmitting={isSubmitting}
          />
        </div>
      )}

      {channels.length === 0 ? (
        <div className="text-center py-16 text-gray-500 bg-white border border-gray-200 rounded-lg">
          <p className="text-sm font-medium mb-1">No notification channels configured</p>
          <p className="text-xs text-gray-400">Click "Add Channel" to configure your first webhook</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {channels.map((channel) => (
            <ChannelCard
              key={channel.channelName}
              channel={channel}
              onDelete={handleDeleteChannel}
              onTest={handleTestChannel}
              testResult={testResultMap[channel.channelName] ?? null}
              isTestingThisChannel={testingChannelName === channel.channelName}
            />
          ))}
        </div>
      )}
    </div>
  );
}
