// StopEventQueue — review and action pending workflow stop events with approval or rejection decisions
import React, { useEffect, useState } from 'react';
import { getStopEvents, reopenStopEventDecision, submitStopEventDecision, resumeBuildRun } from '../api/client';
import type { ApprovalPayload, StopEvent } from '../types';
import { InfoTip } from '../components/Tooltip';

// Build PR-review checkpoints are resolved through the build runner, not the generic intake
// approve/reject flow. Their stop event carries this task name and a build_run_id.
const PR_REVIEW_TASK_NAME = 'build_waiting_pr_review';

// ── Constants ──

const TRUNCATE_ID_LENGTH = 8;
const STOP_EVENT_REFRESH_INTERVAL_MS = 5_000;

const STATUS_BADGE_CLASS_MAP: Record<StopEvent['status'], string> = {
  pending: 'bg-amber-400/10 text-amber-400 border border-amber-400/30',
  approved: 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30',
  modified: 'bg-indigo-400/10 text-indigo-400 border border-indigo-400/30',
  rejected: 'bg-rose-400/10 text-rose-400 border border-rose-400/30',
};

const STATUS_LABEL_MAP: Record<StopEvent['status'], string> = {
  pending: 'Pending',
  approved: 'Approved',
  modified: 'Modified',
  rejected: 'Rejected',
};

// ── Utility Functions ──

function formatDate(dateString: string): string {
  return new Date(dateString).toLocaleString();
}

function truncateId(id: string): string {
  if (id.length <= TRUNCATE_ID_LENGTH) {
    return id;
  }
  return `${id.substring(0, TRUNCATE_ID_LENGTH)}...`;
}

// ── Sub-Components ──

function StatusBadge({ status }: { status: StopEvent['status'] }) {
  const badgeClass = STATUS_BADGE_CLASS_MAP[status];
  const statusLabel = STATUS_LABEL_MAP[status];
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-medium ${badgeClass}`}>
      {status === 'pending' && <span className="w-1 h-1 bg-amber-400 rounded-full animate-pulse" />}
      {statusLabel}
    </span>
  );
}

// Dedicated decision UI for a build PR-review checkpoint: three explicit buttons that
// resolve the PR through the build runner (resume), as an alternative to replying in Discord.
function PrReviewDecision({
  isSubmitting,
  onDecide,
  onClose,
}: {
  isSubmitting: boolean;
  onDecide: (decision: string) => Promise<void>;
  onClose: () => void;
}) {
  const PR_DECISIONS = [
    { value: 'approve', label: 'Approve PR', cls: 'bg-emerald-500 hover:bg-emerald-400 text-gray-950', tip: 'Merge the PR and continue to deployment.' },
    { value: 'reject_code', label: 'Reject — code issue', cls: 'bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/30', tip: 'Send back to the developer to fix the implementation.' },
    { value: 'reject_requirements', label: 'Reject — requirements', cls: 'bg-amber-400/10 hover:bg-amber-400/20 text-amber-400 border border-amber-400/30', tip: 'The requirements were wrong — send back for re-scoping.' },
  ] as const;
  return (
    <div className="space-y-4">
      <div>
        <label className="block text-xs font-medium text-gray-400 uppercase tracking-wider mb-1">PR Review Decision</label>
        <p className="text-xs text-gray-500">Resolve this PR review here as an alternative to replying in Discord.</p>
      </div>
      <div className="space-y-2">
        {PR_DECISIONS.map(({ value, label, cls, tip }) => (
          <button
            key={value}
            type="button"
            disabled={isSubmitting}
            onClick={() => void onDecide(value)}
            className={`w-full flex items-center justify-between px-4 py-2 rounded-lg text-sm font-medium transition-all disabled:opacity-50 ${cls}`}
          >
            <span>{label}</span>
            <InfoTip tip={tip} />
          </button>
        ))}
      </div>
      <button
        type="button"
        onClick={onClose}
        disabled={isSubmitting}
        className="px-4 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-200 text-sm font-medium transition-colors disabled:opacity-50"
      >
        Cancel
      </button>
    </div>
  );
}

interface ReviewPanelProps {
  event: StopEvent;
  onSubmit: (payload: ApprovalPayload) => Promise<void>;
  onPrReviewDecision: (decision: string) => Promise<void>;
  onClose: () => void;
  isSubmitting: boolean;
}

function ReviewPanel({ event, onSubmit, onPrReviewDecision, onClose, isSubmitting }: ReviewPanelProps) {
  const isPrReviewCheckpoint =
    event.payload.taskName === PR_REVIEW_TASK_NAME && !!event.payload.buildRunId;
  const [selectedAction, setSelectedAction] = useState<ApprovalPayload['action']>('approve');
  const [responderEmail, setResponderEmail] = useState('');
  const [comments, setComments] = useState('');
  const [validationError, setValidationError] = useState('');

  const isApproveAction = selectedAction === 'approve';
  const isModifyAction = selectedAction === 'modify';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError('');

    if (!responderEmail.trim()) {
      setValidationError('Please enter your name or email');
      return;
    }
    if (!comments.trim()) {
      setValidationError('Comments are required');
      return;
    }

    const payload: ApprovalPayload = {
      action: selectedAction,
      responderId: responderEmail.trim(),
      comments: comments.trim(),
    };

    await onSubmit(payload);
  };

  const submitButtonClass = isApproveAction
    ? 'bg-emerald-500 hover:bg-emerald-400 text-gray-950 font-semibold'
    : isModifyAction
      ? 'bg-indigo-500 hover:bg-indigo-400 text-gray-950 font-semibold'
      : 'bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/30';

  const submitButtonText = isSubmitting
    ? (isApproveAction ? 'Approving...' : isModifyAction ? 'Submitting...' : 'Rejecting...')
    : (isApproveAction ? 'Approve' : isModifyAction ? 'Mark as Modified' : 'Reject');

  return (
    <div className="fixed inset-0 overflow-hidden z-50">
      {/* Backdrop */}
      <div
        className="bg-black/60 backdrop-blur-sm absolute inset-0"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Panel */}
      <div className="absolute right-0 top-0 h-full w-full max-w-md bg-white dark:bg-gray-900 border-l border-gray-200 dark:border-gray-800 shadow-2xl flex flex-col">
        {/* Header */}
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-800 flex items-center justify-between">
          <h3 className="text-base font-semibold text-gray-50">Review Stop Event</h3>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-200 text-2xl leading-none transition-colors"
            aria-label="Close panel"
          >
            ×
          </button>
        </div>

        {/* Info Section */}
        <div className="px-6 py-4 bg-gray-100/50 dark:bg-gray-800/50 border-b border-gray-200 dark:border-gray-800 overflow-y-auto max-h-[55vh]">
          <div className="space-y-2 text-sm">
            <div className="flex gap-2">
              <span className="text-gray-500 font-medium min-w-[80px]">Workflow:</span>
              <span className="text-gray-100">{event.workflowName}</span>
            </div>
            <div className="flex gap-2">
              <span className="text-gray-500 font-medium min-w-[80px]">Reason:</span>
              <span className="text-gray-100">{event.reason}</span>
            </div>
            {event.summary && (
              <div className="flex gap-2">
                <span className="text-gray-500 font-medium min-w-[80px]">Summary:</span>
                <span className="text-gray-100">{event.summary}</span>
              </div>
            )}
            {event.checkpointId && (
              <div className="flex gap-2">
                <span className="text-gray-500 font-medium min-w-[80px]">Checkpoint:</span>
                <span className="font-mono text-xs text-cyan-400">{event.checkpointId}</span>
              </div>
            )}
            {event.payload.workflowStatus && (
              <div className="flex gap-2">
                <span className="text-gray-500 font-medium min-w-[80px]">Stage:</span>
                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-indigo-400/10 text-indigo-400 border border-indigo-400/30">
                  {event.payload.workflowStatus}
                </span>
              </div>
            )}
            <div className="flex gap-2">
              <span className="text-gray-500 font-medium min-w-[80px]">Created:</span>
              <span className="text-gray-300 text-xs">{formatDate(event.createdAt)}</span>
            </div>
            {event.payload.conversationStatus && (
              <div className="flex gap-2">
                <span className="text-gray-500 font-medium min-w-[80px]">Conv. Status:</span>
                <span className="text-gray-300">{event.payload.conversationStatus}</span>
              </div>
            )}
            {event.payload.escalationState && (
              <div className="flex gap-2">
                <span className="text-gray-500 font-medium min-w-[80px]">Escalation:</span>
                <span className="text-gray-300">{event.payload.escalationState}</span>
              </div>
            )}
          </div>

          {event.payload.lifecycleTimeline && event.payload.lifecycleTimeline.length > 0 && (
            <div className="mt-4 rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-900 p-4">
              <p className="text-xs font-semibold text-gray-300 uppercase tracking-wider mb-2">Lifecycle Timeline</p>
              <ol className="space-y-2">
                {event.payload.lifecycleTimeline.map((timelineStep, timelineIndex) => (
                  <li
                    key={`${timelineStep.stage}-${timelineStep.timestamp}-${timelineIndex}`}
                    className="rounded-md border border-gray-200 dark:border-gray-800 bg-gray-800/50 px-3 py-2"
                  >
                    <p className="text-sm font-medium text-gray-200">{timelineStep.stage}</p>
                    <p className="text-xs text-gray-500">{formatDate(timelineStep.timestamp)}</p>
                    {timelineStep.actorName && (
                      <p className="text-xs text-gray-400">Actor: {timelineStep.actorName}</p>
                    )}
                    {timelineStep.notes && (
                      <p className="text-xs text-gray-400">{timelineStep.notes}</p>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {event.payload.gapAnalysis?.questions.length ? (
            <div className="mt-4 rounded-lg border border-amber-400/30 bg-amber-400/5 p-4">
              <p className="text-xs font-semibold text-amber-300 uppercase tracking-wider mb-2">Gap Questions sent to Product Owner channel</p>
              <ol className="space-y-1 list-decimal pl-5 text-sm text-amber-200">
                {event.payload.gapAnalysis.questions.map((question) => (
                  <li key={`${question.relatedCriterion}-${question.questionText}`}>
                    {question.questionText}
                    {question.relatedCriterion && (
                      <span className="ml-1 text-xs text-amber-400/70">({question.relatedCriterion})</span>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          ) : null}

          {event.payload.poResponses ? (
            <div className="mt-4 rounded-lg border border-emerald-400/30 bg-emerald-400/5 p-4">
              <p className="text-xs font-semibold text-emerald-300 uppercase tracking-wider mb-2">Product Owner Response</p>
              <p className="whitespace-pre-wrap text-sm text-emerald-200">{event.payload.poResponses}</p>
              {event.payload.approvalResponderName && (
                <p className="mt-2 text-xs text-emerald-400/70">
                  Responded by {event.payload.approvalResponderName}
                </p>
              )}
            </div>
          ) : event.payload.poQuestions.length > 0 ? (
            <p className="mt-4 text-sm font-medium text-amber-400">Waiting for a Product Owner reply...</p>
          ) : null}
        </div>

        {/* Form Section */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {isPrReviewCheckpoint ? (
            <PrReviewDecision isSubmitting={isSubmitting} onDecide={onPrReviewDecision} onClose={onClose} />
          ) : (
          <form onSubmit={handleSubmit} className="space-y-5">
            {/* Action Radio Buttons */}
            <div>
              <label className="block text-xs font-medium text-gray-400 uppercase tracking-wider mb-3">
                Decision
              </label>
              <div className="space-y-2">
                {(
                  [
                    {
                      value: 'approve',
                      label: 'Approve',
                      color: 'text-emerald-400',
                      tip: 'The ticket has all the information it needs. The AI will continue processing it and create a Jira ticket.',
                    },
                    {
                      value: 'reject',
                      label: 'Reject',
                      color: 'text-rose-400',
                      tip: 'The ticket cannot be processed. The workflow closes and the requestor is notified in ServiceNow. The event moves to Decision History below — nothing is deleted.',
                    },
                    {
                      value: 'modify',
                      label: 'Modify (needs changes)',
                      color: 'text-indigo-400',
                      tip: 'The ticket needs changes before it can be approved. Use this to flag it for the requestor without fully rejecting it.',
                    },
                  ] as const
                ).map(({ value, label, color, tip }) => (
                  <label key={value} className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="radio"
                      name="action"
                      value={value}
                      checked={selectedAction === value}
                      onChange={() => setSelectedAction(value)}
                      className="accent-cyan-400"
                      disabled={isSubmitting}
                    />
                    <span className={`text-sm ${color}`}>{label}</span>
                    <InfoTip tip={tip} />
                  </label>
                ))}
              </div>
            </div>

            {/* Responder Email */}
            <div>
              <label htmlFor="responderEmail" className="block text-xs font-medium text-gray-400 uppercase tracking-wider mb-1.5">
                Your ID (email or username) <span className="text-rose-400">*</span>
              </label>
              <input
                type="text"
                id="responderEmail"
                value={responderEmail}
                onChange={(e) => setResponderEmail(e.target.value)}
                className="w-full px-3 py-2 rounded-lg text-sm bg-white border border-gray-300 text-gray-900 placeholder-gray-400 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500"
                placeholder="your.name@example.com"
                required
                disabled={isSubmitting}
              />
            </div>

            {/* Comments */}
            <div>
              <label htmlFor="comments" className="block text-xs font-medium text-gray-400 uppercase tracking-wider mb-1.5">
                Comments <span className="text-rose-400">*</span>
              </label>
              <textarea
                id="comments"
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                rows={4}
                className="w-full px-3 py-2 rounded-lg text-sm bg-white border border-gray-300 text-gray-900 placeholder-gray-400 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500"
                placeholder="Enter your review comments..."
                required
                disabled={isSubmitting}
              />
            </div>

            {/* Validation Error */}
            {validationError && (
              <div className="text-sm text-rose-400 bg-rose-400/10 border border-rose-400/30 px-3 py-2 rounded-lg">
                {validationError}
              </div>
            )}

            {/* Action Buttons */}
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={isSubmitting}
                className={`flex-1 px-4 py-2 rounded-lg text-sm font-medium transition-all duration-150 disabled:opacity-50 disabled:cursor-not-allowed ${submitButtonClass}`}
              >
                {submitButtonText}
              </button>
              <button
                type="button"
                onClick={onClose}
                disabled={isSubmitting}
                className="px-4 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-200 text-sm font-medium transition-colors disabled:opacity-50"
              >
                Cancel
              </button>
            </div>
          </form>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Bulk Action Bar ──

interface BulkActionBarProps {
  count: number;
  onApproveAll: (responderId: string) => Promise<void>;
  onRejectAll: (responderId: string) => Promise<void>;
  onClear: () => void;
  isBusy: boolean;
}

function BulkActionBar({ count, onApproveAll, onRejectAll, onClear, isBusy }: BulkActionBarProps) {
  const [responderId, setResponderId] = React.useState('');
  const [validationError, setValidationError] = React.useState('');

  const withValidation = (action: (id: string) => Promise<void>) => async () => {
    if (!responderId.trim()) {
      setValidationError('Enter your name or email first');
      return;
    }
    setValidationError('');
    await action(responderId.trim());
  };

  return (
    <div className="flex flex-wrap items-center gap-3 px-4 py-3 bg-cyan-500/10 border border-cyan-500/30 rounded-xl mb-3">
      <span className="text-sm font-semibold text-cyan-300 shrink-0">
        {count} selected
      </span>
      <input
        type="text"
        value={responderId}
        onChange={(e) => { setResponderId(e.target.value); setValidationError(''); }}
        placeholder="Your name or email"
        disabled={isBusy}
        className="flex-1 min-w-[160px] max-w-[240px] px-3 py-1.5 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500 disabled:opacity-50"
      />
      {validationError && <span className="text-xs text-rose-400">{validationError}</span>}
      <button
        type="button"
        disabled={isBusy}
        onClick={() => void withValidation(onApproveAll)()}
        className="px-3 py-1.5 rounded-lg text-sm font-semibold bg-emerald-500 hover:bg-emerald-400 text-gray-950 disabled:opacity-50 transition-colors"
      >
        {isBusy ? 'Working…' : `Approve ${count}`}
      </button>
      <button
        type="button"
        disabled={isBusy}
        onClick={() => void withValidation(onRejectAll)()}
        className="px-3 py-1.5 rounded-lg text-sm font-semibold bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/30 disabled:opacity-50 transition-colors"
      >
        {isBusy ? 'Working…' : `Reject ${count}`}
      </button>
      <button
        type="button"
        disabled={isBusy}
        onClick={onClear}
        className="text-xs text-gray-500 hover:text-gray-300 transition-colors"
      >
        Clear
      </button>
    </div>
  );
}

interface EventTableProps {
  events: StopEvent[];
  showReviewButton: boolean;
  onReview: (event: StopEvent) => void;
  showReopenButton?: boolean;
  onReopen?: (event: StopEvent) => Promise<void>;
  isReopening?: boolean;
  emptyMessage?: string;
  emptySubMessage?: string;
  selectedIds?: Set<string>;
  onToggleSelect?: (id: string) => void;
  onSelectAll?: (allIds: string[]) => void;
}

function EventTable({
  events,
  showReviewButton,
  onReview,
  showReopenButton = false,
  onReopen,
  isReopening = false,
  emptyMessage = 'No events to display',
  emptySubMessage,
  selectedIds,
  onToggleSelect,
  onSelectAll,
}: EventTableProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const hasCheckboxes = Boolean(selectedIds && onToggleSelect && onSelectAll);
  const allSelected = hasCheckboxes && events.length > 0 && events.every((e) => selectedIds!.has(e.id));
  const someSelected = hasCheckboxes && events.some((e) => selectedIds!.has(e.id));

  const handleCopyId = (id: string) => {
    void navigator.clipboard.writeText(id);
    setCopiedId(id);
    window.setTimeout(() => setCopiedId(null), 1500);
  };

  if (events.length === 0) {
    return (
      <div className="text-center py-12">
        <p className="text-4xl mb-3">🎉</p>
        <p className="text-sm font-medium text-gray-300">{emptyMessage}</p>
        {emptySubMessage && <p className="text-xs text-gray-500 mt-1">{emptySubMessage}</p>}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="min-w-full">
        <thead>
          <tr className="border-b border-gray-200 dark:border-gray-800">
            {hasCheckboxes && (
              <th className="px-4 py-3 w-10">
                <input
                  type="checkbox"
                  checked={allSelected}
                  ref={(el) => { if (el) el.indeterminate = someSelected && !allSelected; }}
                  onChange={() => onSelectAll!(allSelected ? [] : events.map((e) => e.id))}
                  className="accent-cyan-400 cursor-pointer w-4 h-4"
                  aria-label="Select all"
                />
              </th>
            )}
            <th className="px-6 py-3 text-left">
              <span className="text-xs font-medium text-gray-500 uppercase tracking-wider flex items-center">
                ID
                <InfoTip tip="A short ID that identifies this stop event. Click it to copy the full ID to your clipboard." />
              </span>
            </th>
            <th className="px-6 py-3 text-left">
              <span className="text-xs font-medium text-gray-500 uppercase tracking-wider">Workflow</span>
            </th>
            <th className="px-6 py-3 text-left">
              <span className="text-xs font-medium text-gray-500 uppercase tracking-wider flex items-center">
                Reason
                <InfoTip tip="Why the AI stopped and asked for human input — usually because the ticket is missing key information." />
              </span>
            </th>
            <th className="px-6 py-3 text-left">
              <span className="text-xs font-medium text-gray-500 uppercase tracking-wider flex items-center">
                Created At
                <InfoTip tip="When the AI paused and sent this to the approval queue." />
              </span>
            </th>
            <th className="px-6 py-3 text-left">
              <span className="text-xs font-medium text-gray-500 uppercase tracking-wider flex items-center">
                Status
                <InfoTip tip="Pending = waiting for your decision. Approved/Modified/Rejected = already handled." />
              </span>
            </th>
            {(showReviewButton || showReopenButton) && (
              <th className="px-6 py-3 text-left">
                <span className="text-xs font-medium text-gray-500 uppercase tracking-wider">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-800/50">
          {events.map((event) => (
            <tr
              key={event.id}
              className={`hover:bg-gray-50 dark:hover:bg-gray-800/30 transition-colors ${
                selectedIds?.has(event.id) ? 'bg-cyan-500/5' : ''
              }`}
            >
              {hasCheckboxes && (
                <td className="px-4 py-4 w-10">
                  <input
                    type="checkbox"
                    checked={selectedIds!.has(event.id)}
                    onChange={() => onToggleSelect!(event.id)}
                    className="accent-cyan-400 cursor-pointer w-4 h-4"
                    aria-label={`Select event ${event.id}`}
                  />
                </td>
              )}
              <td className="px-6 py-4 whitespace-nowrap" title={event.id}>
                <button
                  onClick={() => handleCopyId(event.id)}
                  className="font-mono text-xs text-cyan-400 hover:text-cyan-300 transition-colors"
                  title="Click to copy full ID"
                >
                  {copiedId === event.id ? 'Copied!' : truncateId(event.id)}
                </button>
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-200">
                {event.workflowName}
              </td>
              <td className="px-6 py-4 text-sm text-gray-300 max-w-[200px]">
                <div className="truncate">{event.reason}</div>
                {event.summary && <div className="mt-0.5 text-xs text-gray-500 truncate">{event.summary}</div>}
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-xs text-gray-500">
                {formatDate(event.createdAt)}
              </td>
              <td className="px-6 py-4 whitespace-nowrap">
                <div className="flex items-center gap-1.5">
                  <StatusBadge status={event.status} />
                  {event.payload.escalationState === 'escalated' && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-orange-500/10 text-orange-400 border border-orange-500/40">
                      <span className="w-1 h-1 bg-orange-400 rounded-full animate-pulse" />
                      Escalated
                    </span>
                  )}
                </div>
              </td>
              {(showReviewButton || showReopenButton) && (
                <td className="px-6 py-4 whitespace-nowrap">
                  <div className="flex items-center gap-2">
                    {showReviewButton ? (
                      <button
                        onClick={() => onReview(event)}
                        className="text-xs bg-cyan-500/10 text-cyan-400 border border-cyan-500/30 px-3 py-1.5 rounded-lg hover:bg-cyan-500/20 transition-colors"
                      >
                        Review
                      </button>
                    ) : null}
                    {showReopenButton && event.status === 'rejected' && onReopen ? (
                      <button
                        onClick={() => void onReopen(event)}
                        disabled={isReopening}
                        className="text-xs bg-amber-400/10 text-amber-400 border border-amber-400/30 px-3 py-1.5 rounded-lg hover:bg-amber-400/20 transition-colors disabled:opacity-50"
                      >
                        Reopen
                      </button>
                    ) : null}
                  </div>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── Main Component ──

export default function StopEventQueue() {
  const [allEvents, setAllEvents] = useState<StopEvent[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<StopEvent | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isReopening, setIsReopening] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [isBulkBusy, setIsBulkBusy] = useState(false);

  const isPanelOpen = selectedEvent !== null;

  const fetchStopEventList = async (shouldShowLoadingState: boolean = true) => {
    if (shouldShowLoadingState) {
      setIsLoading(true);
    }
    setErrorMessage(null);
    try {
      const events = await getStopEvents();
      setAllEvents(events);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Failed to load stop events');
    } finally {
      if (shouldShowLoadingState) {
        setIsLoading(false);
      }
    }
  };

  const handleSubmitDecision = async (payload: ApprovalPayload) => {
    if (!selectedEvent) return;

    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      await submitStopEventDecision(selectedEvent.id, payload);
      await fetchStopEventList();
      setSelectedEvent(null);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Failed to submit decision');
    } finally {
      setIsSubmitting(false);
    }
  };

  // PR-review build checkpoints resolve through the build runner (resume), not the generic
  // intake approve/reject flow — so route the decision to the build run's resume endpoint.
  const handlePrReviewDecision = async (decision: string) => {
    const buildRunId = selectedEvent?.payload.buildRunId;
    if (!buildRunId) return;
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      await resumeBuildRun(buildRunId, { responderInput: decision, resumeContext: 'pr_review_decision' });
      await fetchStopEventList();
      setSelectedEvent(null);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Failed to submit PR review decision');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReviewEvent = (event: StopEvent) => {
    setSelectedEvent(event);
  };

  const handleReopenEvent = async (event: StopEvent) => {
    setIsReopening(true);
    setErrorMessage(null);
    try {
      await reopenStopEventDecision(event.id, 'admin-console', 'Reopened from Stop Event Queue.');
      await fetchStopEventList(false);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Failed to reopen stop event');
    } finally {
      setIsReopening(false);
    }
  };

  const handleClosePanel = () => {
    if (!isSubmitting) {
      setSelectedEvent(null);
    }
  };

  const handleToggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  const handleSelectAll = (ids: string[]) => {
    setSelectedIds(new Set(ids));
  };

  const handleBulkAction = async (action: 'approve' | 'reject', responderId: string) => {
    setIsBulkBusy(true);
    setErrorMessage(null);
    const payload: ApprovalPayload = {
      action,
      responderId,
      comments: action === 'approve' ? 'Bulk approved from Review Queue.' : 'Bulk rejected from Review Queue.',
    };
    try {
      await Promise.all([...selectedIds].map((id) => submitStopEventDecision(id, payload)));
      setSelectedIds(new Set());
      await fetchStopEventList(false);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Bulk action failed');
    } finally {
      setIsBulkBusy(false);
    }
  };

  useEffect(() => {
    fetchStopEventList();

    const refreshTimerId = window.setInterval(() => {
      fetchStopEventList(false);
    }, STOP_EVENT_REFRESH_INTERVAL_MS);

    return () => window.clearInterval(refreshTimerId);
  }, []);

  const pendingEvents = allEvents.filter((event) => event.status === 'pending');
  const resolvedEvents = allEvents.filter((event) => event.status !== 'pending');
  const hasPendingEvents = pendingEvents.length > 0;
  const hasResolvedEvents = resolvedEvents.length > 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-900 dark:text-gray-50">Review Queue</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
          Tickets the AI paused on because it needed human input. Review the context, then approve, reject, or request changes.
        </p>
      </div>

      {/* What is this page? */}
      <div className="bg-indigo-500/5 border border-indigo-500/20 rounded-xl p-4 text-sm space-y-1">
        <p className="text-indigo-600 dark:text-indigo-300 font-medium flex items-center gap-1.5">
          <span>ⓘ</span> How this works
        </p>
        <p className="text-gray-600 dark:text-indigo-200/70">
          When the AI detects a ticket is missing required information, it posts clarifying questions to your messaging channel
          (Discord / Teams / Slack) and creates a <strong>stop event</strong> here. Once the Product Owner replies,
          the AI resumes automatically. You can also manually <strong>Approve</strong> (accept the ticket as-is),
          <strong> Reject</strong> (close the request), or <strong>Modify</strong> (flag it as needs-changes) from this page.
          Resolved events stay visible below so you have a full audit trail.
        </p>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-14 bg-white dark:bg-gray-200 dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl animate-pulse" />
          ))}
        </div>
      )}

      {/* Error State */}
      {errorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          <strong className="font-semibold">Error:</strong> {errorMessage}
        </div>
      )}

      {/* Content */}
      {!isLoading && (
        <>
          {/* Pending Events Section */}
          <section>
            <div className="flex items-center gap-2 mb-3">
              <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider">Pending Events</h2>
              {hasPendingEvents && (
                <span className="inline-flex items-center justify-center px-2 py-0.5 text-xs font-bold text-gray-950 bg-amber-400 rounded-full animate-pulse">
                  {pendingEvents.length}
                </span>
              )}
            </div>
            {selectedIds.size > 0 && (
              <BulkActionBar
                count={selectedIds.size}
                onApproveAll={(id) => handleBulkAction('approve', id)}
                onRejectAll={(id) => handleBulkAction('reject', id)}
                onClear={() => setSelectedIds(new Set())}
                isBusy={isBulkBusy}
              />
            )}
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-lg shadow-black/20 overflow-hidden">
              <EventTable
                events={pendingEvents}
                showReviewButton={true}
                onReview={handleReviewEvent}
                emptyMessage="No tickets waiting for review!"
                emptySubMessage="The AI is processing everything automatically."
                selectedIds={selectedIds}
                onToggleSelect={handleToggleSelect}
                onSelectAll={handleSelectAll}
              />
            </div>
          </section>

          {/* Resolved Events Section — always render so users know where rejected items go */}
          <section>
            <div className="flex items-center gap-2 mb-3">
              <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1">
                Decision History
                <InfoTip tip="Every ticket that has been approved, rejected, or marked as needs-changes appears here. Rejected and modified tickets don't disappear — they're archived so you have a full audit trail. You can reopen a rejected event if the requestor provides more information." />
              </h2>
              {hasResolvedEvents && (
                <span className="text-xs text-gray-500 dark:text-gray-600">{resolvedEvents.length} resolved</span>
              )}
            </div>
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-lg shadow-black/20 overflow-hidden">
              <EventTable
                events={resolvedEvents}
                showReviewButton={false}
                onReview={handleReviewEvent}
                showReopenButton={true}
                onReopen={handleReopenEvent}
                isReopening={isReopening}
                emptyMessage="No decisions made yet"
                emptySubMessage="Approved, rejected, and modified tickets will appear here."
              />
            </div>
          </section>
        </>
      )}

      {/* Review Panel */}
      {isPanelOpen && selectedEvent && (
        <ReviewPanel
          event={selectedEvent}
          onSubmit={handleSubmitDecision}
          onPrReviewDecision={handlePrReviewDecision}
          onClose={handleClosePanel}
          isSubmitting={isSubmitting}
        />
      )}
    </div>
  );
}
