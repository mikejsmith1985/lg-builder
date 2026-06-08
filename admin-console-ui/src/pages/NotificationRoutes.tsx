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
import { InfoTip } from '../components/Tooltip';

// ── Constants ───────────────────────────────────────────────────────────────

const NOTIFICATION_PLATFORMS: { value: NotificationPlatform; label: string; hint: string; color: string }[] = [
  {
    value: 'discord',
    label: 'Discord',
    hint: 'In Discord: Server Settings → Integrations → Webhooks → New Webhook',
    color: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/30',
  },
  {
    value: 'teams',
    label: 'Microsoft Teams',
    hint: 'In Teams: Channel → ··· → Connectors → Incoming Webhook → Configure',
    color: 'bg-blue-500/10 text-blue-400 border-blue-500/30',
  },
  {
    value: 'slack',
    label: 'Slack',
    hint: 'In Slack: Your App → Incoming Webhooks → Add New Webhook to Workspace',
    color: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30',
  },
  {
    value: 'webex',
    label: 'Webex',
    hint: 'At developer.webex.com: My Apps → Create a New App → Incoming Webhook',
    color: 'bg-orange-500/10 text-orange-400 border-orange-500/30',
  },
];

const PLATFORM_BADGE_CLASS: Record<NotificationPlatform, string> = {
  discord: 'bg-indigo-500/10 text-indigo-400 border border-indigo-500/30',
  teams: 'bg-blue-500/10 text-blue-400 border border-blue-500/30',
  slack: 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/30',
  webex: 'bg-orange-500/10 text-orange-400 border border-orange-500/30',
};

const DEFAULT_NEW_CHANNEL: NotificationChannel = {
  channelName: '',
  platform: 'discord',
  webhookUrl: '',
  isEnabled: true,
  notifyOnStop: true,
  notifyOnComplete: false,
  notifyOnError: true,
  notifyOnTriggerError: false,
};

const HTTPS_URL_PREFIX = 'https://';

// ── Helpers ─────────────────────────────────────────────────────────────────

function getPlatformLabel(platform: NotificationPlatform): string {
  return NOTIFICATION_PLATFORMS.find((p) => p.value === platform)?.label ?? platform;
}

function getPlatformHint(platform: NotificationPlatform): string {
  return NOTIFICATION_PLATFORMS.find((p) => p.value === platform)?.hint ?? '';
}

function validateWebhookUrl(url: string): boolean {
  return url.trim().startsWith(HTTPS_URL_PREFIX) && url.trim().length > HTTPS_URL_PREFIX.length;
}

// ── Shared form components ──────────────────────────────────────────────────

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
      className={`w-full px-3 py-2 rounded-lg text-sm appearance-none
        bg-white border border-gray-300 text-gray-900
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    >
      {children}
    </select>
  );
}

// ── Channel card ────────────────────────────────────────────────────────────

interface ChannelCardProps {
  channel: NotificationChannel;
  onDelete: (channelName: string) => Promise<void>;
  onTest: (channelName: string) => Promise<void>;
  testResult: { success: boolean; message: string } | null;
  isTestingThisChannel: boolean;
}

function ChannelCard({ channel, onDelete, onTest, testResult, isTestingThisChannel }: ChannelCardProps) {
  const [isDeleting, setIsDeleting] = useState(false);

  const handleDeleteClick = async () => {
    if (!window.confirm(`Delete channel "${channel.channelName}"? This cannot be undone.`)) return;
    setIsDeleting(true);
    try {
      await onDelete(channel.channelName);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className={`bg-white dark:bg-gray-900 border rounded-xl p-4 shadow-lg shadow-black/20 transition-all duration-150 ${
      channel.isEnabled ? 'border-gray-800 hover:border-gray-300 dark:hover:border-gray-700' : 'border-gray-800 opacity-60'
    }`}>
      <div className="flex items-start justify-between mb-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-100">{channel.channelName}</h3>
          <span className={`inline-block mt-1 px-2 py-0.5 text-xs font-medium rounded-full border ${PLATFORM_BADGE_CLASS[channel.platform]}`}>
            {getPlatformLabel(channel.platform)}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {!channel.isEnabled && (
            <span className="px-2 py-0.5 text-xs font-medium bg-gray-800 text-gray-500 rounded-full border border-gray-300 dark:border-gray-700">
              Disabled
            </span>
          )}
          {channel.isEnabled && (
            <span className="w-1.5 h-1.5 bg-emerald-400 rounded-full animate-pulse" title="Active" />
          )}
        </div>
      </div>

      <p className="text-xs font-mono text-gray-500 truncate mb-3 flex items-center gap-1" title={channel.webhookUrl}>
        <span className="text-gray-600">URL:</span> {channel.webhookUrl}
        <InfoTip tip="The webhook URL Discord/Teams/Slack/Webex gave you. This is where the AI sends messages when a ticket needs your attention." />
      </p>

      {/* Event toggles */}
      <div className="flex gap-2 flex-wrap mb-4">
        <EventBadge label="On Stop" isActive={channel.notifyOnStop} />
        <EventBadge label="On Complete" isActive={channel.notifyOnComplete} />
        <EventBadge label="On Error" isActive={channel.notifyOnError} />
        <EventBadge label="Infra Alerts" isActive={channel.notifyOnTriggerError} />
      </div>

      <div className="flex items-center gap-2 flex-wrap">
        <button
          type="button"
          onClick={() => onTest(channel.channelName)}
          disabled={isTestingThisChannel || isDeleting}
          className="text-xs bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-300 px-3 py-1.5 rounded-lg transition-colors disabled:opacity-50"
        >
          {isTestingThisChannel ? 'Sending...' : 'Send Test'}
        </button>
        <button
          type="button"
          onClick={handleDeleteClick}
          disabled={isDeleting || isTestingThisChannel}
          className="text-xs bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-rose-400 px-3 py-1.5 rounded-lg transition-colors disabled:opacity-50"
        >
          {isDeleting ? 'Deleting...' : 'Delete'}
        </button>
        {testResult && (
          <span className={`text-xs font-medium ${testResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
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

function EventBadge({ label, isActive }: EventBadgeProps) {
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full font-medium border ${
      isActive
        ? 'bg-emerald-400/10 text-emerald-400 border-emerald-400/30'
        : 'bg-gray-800 text-gray-500 border-gray-700'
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

function AddChannelForm({ onSubmit, onCancel, isSubmitting }: AddChannelFormProps) {
  const [formValues, setFormValues] = useState<NotificationChannel>({ ...DEFAULT_NEW_CHANNEL });
  const [hasSubmitAttempted, setHasSubmitAttempted] = useState(false);

  const isUrlInvalid = hasSubmitAttempted && formValues.webhookUrl.trim() && !validateWebhookUrl(formValues.webhookUrl);
  const selectedPlatformHint = getPlatformHint(formValues.platform);

  const handleFieldChange = <Key extends keyof NotificationChannel>(field: Key, value: NotificationChannel[Key]) => {
    setFormValues((prev) => ({ ...prev, [field]: value }));
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setHasSubmitAttempted(true);
    if (!formValues.channelName.trim() || !validateWebhookUrl(formValues.webhookUrl)) return;
    await onSubmit(formValues);
    setFormValues({ ...DEFAULT_NEW_CHANNEL });
    setHasSubmitAttempted(false);
  };

  return (
    <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-6 shadow-lg shadow-black/20">
      <h3 className="text-sm font-semibold text-gray-100 mb-5">Add Notification Channel</h3>
      <form onSubmit={handleSubmit} className="space-y-5">
        {/* Platform + Name row */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="channel-platform" className="block text-xs font-medium text-gray-400 mb-1.5">
              Platform <span className="text-rose-400">*</span>
            </label>
            <DarkSelect
              id="channel-platform"
              value={formValues.platform}
              onChange={(e) => handleFieldChange('platform', e.target.value as NotificationPlatform)}
              disabled={isSubmitting}
            >
              {NOTIFICATION_PLATFORMS.map((p) => (
                <option key={p.value} value={p.value}>{p.label}</option>
              ))}
            </DarkSelect>
          </div>
          <div>
            <label htmlFor="channel-name" className="block text-xs font-medium text-gray-400 mb-1.5">
              Channel Name <span className="text-rose-400">*</span>
            </label>
            <DarkInput
              id="channel-name"
              type="text"
              value={formValues.channelName}
              onChange={(e) => handleFieldChange('channelName', e.target.value)}
              required
              disabled={isSubmitting}
              placeholder="Engineering Alerts"
            />
          </div>
        </div>

        {/* Webhook URL */}
        <div>
          <label htmlFor="channel-webhook-url" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
            Webhook URL <span className="text-rose-400 ml-0.5">*</span>
            <InfoTip tip="The webhook URL Discord/Teams/Slack/Webex gave you. This is where the AI sends messages when a ticket needs your attention. It must start with https://" />
          </label>
          <DarkInput
            id="channel-webhook-url"
            type="url"
            value={formValues.webhookUrl}
            onChange={(e) => handleFieldChange('webhookUrl', e.target.value)}
            required
            disabled={isSubmitting}
            placeholder="https://..."
            className={isUrlInvalid ? 'border-rose-500' : ''}
          />
          {isUrlInvalid && (
            <p className="mt-1 text-xs text-rose-400">Webhook URL must start with https://</p>
          )}
          {selectedPlatformHint && (
            <p className="mt-1 text-xs text-gray-500">💡 {selectedPlatformHint}</p>
          )}
        </div>

        {/* Notification event toggles */}
        <fieldset>
          <legend className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-2">
            Notify on Events
            <InfoTip tip="Choose which events will trigger a notification to this channel." />
          </legend>
          <div className="flex flex-wrap gap-5">
            <CheckboxField
              id="notify-on-stop"
              label="Workflow Stopped (human review needed)"
              isChecked={formValues.notifyOnStop}
              onChange={(checked) => handleFieldChange('notifyOnStop', checked)}
              isDisabled={isSubmitting}
            />
            <CheckboxField
              id="notify-on-complete"
              label="Workflow Completed"
              isChecked={formValues.notifyOnComplete}
              onChange={(checked) => handleFieldChange('notifyOnComplete', checked)}
              isDisabled={isSubmitting}
            />
            <CheckboxField
              id="notify-on-error"
              label="Workflow Error"
              isChecked={formValues.notifyOnError}
              onChange={(checked) => handleFieldChange('notifyOnError', checked)}
              isDisabled={isSubmitting}
            />
            <CheckboxField
              id="notify-on-trigger-error"
              label="Infrastructure Alerts (trigger failures)"
              isChecked={formValues.notifyOnTriggerError}
              onChange={(checked) => handleFieldChange('notifyOnTriggerError', checked)}
              isDisabled={isSubmitting}
            />
          </div>
        </fieldset>

        {/* Enabled toggle */}
        <CheckboxField
          id="channel-is-enabled"
          label="Enable this channel immediately"
          isChecked={formValues.isEnabled}
          onChange={(checked) => handleFieldChange('isEnabled', checked)}
          isDisabled={isSubmitting}
        />

        {/* Actions */}
        <div className="flex gap-3 pt-1">
          <button
            type="submit"
            disabled={isSubmitting}
            className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isSubmitting ? 'Adding...' : 'Add Channel'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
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

function CheckboxField({ id, label, isChecked, onChange, isDisabled = false }: CheckboxFieldProps) {
  return (
    <label htmlFor={id} className="flex items-center gap-2 cursor-pointer hover:text-gray-100 transition-colors">
      <input
        id={id}
        type="checkbox"
        checked={isChecked}
        onChange={(e) => onChange(e.target.checked)}
        disabled={isDisabled}
        className="h-4 w-4 accent-cyan-400 border-gray-700 rounded"
      />
      <span className="text-sm text-gray-300">{label}</span>
    </label>
  );
}

// ── Main page component ─────────────────────────────────────────────────────

export default function NotificationRoutes() {
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadErrorMessage, setLoadErrorMessage] = useState<string | null>(null);
  const [isFormVisible, setIsFormVisible] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitErrorMessage, setSubmitErrorMessage] = useState<string | null>(null);
  const [testResultMap, setTestResultMap] = useState<Record<string, { success: boolean; message: string }>>({});
  const [testingChannelName, setTestingChannelName] = useState<string | null>(null);

  const fetchChannels = async () => {
    setIsLoading(true);
    setLoadErrorMessage(null);
    try {
      const fetched = await getAdminConfig();
      setChannels(fetched.notificationChannels);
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
      const saved = await addNotificationChannel(channel);
      setChannels((prev) => [...prev, saved]);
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
      setChannels((prev) => prev.filter((c) => c.channelName !== channelName));
      setTestResultMap((prev) => {
        const updated = { ...prev };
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
      setTestResultMap((prev) => ({ ...prev, [channelName]: result }));
    } catch {
      setTestResultMap((prev) => ({
        ...prev,
        [channelName]: { success: false, message: 'Test failed — check webhook URL.' },
      }));
    } finally {
      setTestingChannelName(null);
    }
  };

  if (isLoading) {
    return (
      <div className="space-y-4">
        <p className="sr-only">Loading notification channels...</p>
        {[1, 2].map((i) => (
          <div key={i} className="h-32 bg-white dark:bg-gray-200 dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl animate-pulse" />
        ))}
      </div>
    );
  }

  if (loadErrorMessage) {
    return (
      <div className="space-y-4">
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {loadErrorMessage}
        </div>
        <button
          onClick={fetchChannels}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-colors"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-semibold text-gray-50">Notification Channels</h1>
          <p className="text-sm text-gray-400 mt-1">
            Send webhook alerts to Discord, Teams, Slack, or Webex when workflows stop, complete, or error
          </p>
        </div>
        {!isFormVisible && (
          <button
            onClick={() => setIsFormVisible(true)}
            className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 hover:scale-[1.01]"
          >
            + Add Channel
          </button>
        )}
      </div>

      {submitErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {submitErrorMessage}
        </div>
      )}

      {isFormVisible && (
        <AddChannelForm
          onSubmit={handleAddChannel}
          onCancel={() => setIsFormVisible(false)}
          isSubmitting={isSubmitting}
        />
      )}

      {channels.length === 0 ? (
        <div className="text-center py-16 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl">
          <p className="text-3xl mb-3">📡</p>
          <p className="text-sm font-medium text-gray-300">No notification channels configured</p>
          <p className="text-xs text-gray-500 mt-1">Click "Add Channel" to configure your first webhook</p>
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
