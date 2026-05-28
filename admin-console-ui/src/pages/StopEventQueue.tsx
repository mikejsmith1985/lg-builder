// StopEventQueue — review and action pending workflow stop events with approval or rejection decisions
import React, { useEffect, useState } from 'react';
import { getStopEvents, reopenStopEventDecision, submitStopEventDecision } from '../api/client';
import type { ApprovalPayload, StopEvent } from '../types';

// ── Constants ──

const TRUNCATE_ID_LENGTH = 8;
const STOP_EVENT_REFRESH_INTERVAL_MS = 5_000;

const STATUS_BADGE_CLASS_MAP: Record<StopEvent['status'], string> = {
  pending: 'bg-orange-100 text-orange-800',
  approved: 'bg-green-100 text-green-800',
  modified: 'bg-yellow-100 text-yellow-800',
  rejected: 'bg-red-100 text-red-800',
};

const STATUS_LABEL_MAP: Record<StopEvent['status'], string> = {
  pending: 'Pending',
  approved: 'Approved',
  modified: 'Modified',
  rejected: 'Rejected',
};

// ── Utility Functions ──

/**
 * formatDate — convert ISO date string to human-readable format
 */
function formatDate(dateString: string): string {
  return new Date(dateString).toLocaleString();
}

/**
 * truncateId — shorten ID to first N characters with ellipsis
 */
function truncateId(id: string): string {
  if (id.length <= TRUNCATE_ID_LENGTH) {
    return id;
  }
  return `${id.substring(0, TRUNCATE_ID_LENGTH)}...`;
}

// ── Sub-Components ──

/**
 * StatusBadge — displays color-coded badge for stop event status
 */
function StatusBadge({ status }: { status: StopEvent['status'] }) {
  const badgeClass = STATUS_BADGE_CLASS_MAP[status];
  const statusLabel = STATUS_LABEL_MAP[status];

  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${badgeClass}`}>
      {statusLabel}
    </span>
  );
}

interface ReviewPanelProps {
  event: StopEvent;
  onSubmit: (payload: ApprovalPayload) => Promise<void>;
  onClose: () => void;
  isSubmitting: boolean;
}

/**
 * ReviewPanel — right-side drawer for reviewing and acting on pending stop events
 */
function ReviewPanel({ event, onSubmit, onClose, isSubmitting }: ReviewPanelProps) {
  const [selectedAction, setSelectedAction] = useState<ApprovalPayload['action']>('approve');
  const [responderEmail, setResponderEmail] = useState('');
  const [comments, setComments] = useState('');
  const [validationError, setValidationError] = useState('');

  const isApproveAction = selectedAction === 'approve';
  const isModifyAction = selectedAction === 'modify';

  /**
   * handleSubmit — validate form and submit approval/rejection decision
   */
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError('');

    // Validate responder ID not empty (email or username)
    if (!responderEmail.trim()) {
      setValidationError('Please enter your name or email');
      return;
    }

    // Validate comments not empty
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
    ? 'bg-green-600 hover:bg-green-700 text-white'
    : isModifyAction
      ? 'bg-yellow-600 hover:bg-yellow-700 text-white'
      : 'bg-red-600 hover:bg-red-700 text-white';

  const submitButtonText = isSubmitting
    ? (isApproveAction ? 'Approving...' : isModifyAction ? 'Submitting...' : 'Rejecting...')
    : (isApproveAction ? 'Approve' : isModifyAction ? 'Mark as Modified' : 'Reject');

  return (
    <div className="fixed inset-0 overflow-hidden z-50">
      {/* Backdrop */}
      <div 
        className="bg-black bg-opacity-30 absolute inset-0" 
        onClick={onClose}
        aria-hidden="true"
      />
      
      {/* Panel */}
      <div className="absolute right-0 top-0 h-full w-full max-w-md bg-white shadow-xl flex flex-col">
        {/* Header */}
        <div className="px-6 py-4 border-b border-gray-200 flex items-center justify-between">
          <h3 className="text-lg font-semibold text-gray-900">Review Stop Event</h3>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-500 text-2xl leading-none"
            aria-label="Close panel"
          >
            ×
          </button>
        </div>

        {/* Info Section */}
        <div className="px-6 py-4 bg-gray-50 border-b border-gray-200">
          <div className="space-y-2 text-sm">
            <div>
              <span className="font-medium text-gray-700">Workflow:</span>
              <span className="ml-2 text-gray-900">{event.workflowName}</span>
            </div>
            <div>
              <span className="font-medium text-gray-700">Reason:</span>
              <span className="ml-2 text-gray-900">{event.reason}</span>
            </div>
            {event.summary && (
              <div>
                <span className="font-medium text-gray-700">Summary:</span>
                <span className="ml-2 text-gray-900">{event.summary}</span>
              </div>
            )}
            {event.checkpointId && (
              <div>
                <span className="font-medium text-gray-700">Checkpoint:</span>
                <span className="ml-2 font-mono text-xs text-gray-500">{event.checkpointId}</span>
              </div>
            )}
            {event.payload.workflowStatus && (
              <div>
                <span className="font-medium text-gray-700">Workflow stage:</span>
                <span className="ml-2 inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800">
                  {event.payload.workflowStatus}
                </span>
              </div>
            )}
            <div>
              <span className="font-medium text-gray-700">Created:</span>
              <span className="ml-2 text-gray-900">{formatDate(event.createdAt)}</span>
            </div>
            {event.payload.conversationStatus && (
              <div>
                <span className="font-medium text-gray-700">Conversation status:</span>
                <span className="ml-2 text-gray-900">{event.payload.conversationStatus}</span>
              </div>
            )}
            {event.payload.escalationState && (
              <div>
                <span className="font-medium text-gray-700">Escalation state:</span>
                <span className="ml-2 text-gray-900">{event.payload.escalationState}</span>
              </div>
            )}
          </div>
          {event.payload.lifecycleTimeline && event.payload.lifecycleTimeline.length > 0 && (
            <div className="mt-4 rounded-lg border border-gray-200 bg-white p-4">
              <p className="text-sm font-semibold text-gray-900">Lifecycle Timeline</p>
              <ol className="mt-2 space-y-2">
                {event.payload.lifecycleTimeline.map((timelineStep, timelineIndex) => (
                  <li
                    key={`${timelineStep.stage}-${timelineStep.timestamp}-${timelineIndex}`}
                    className="rounded-md border border-gray-100 bg-gray-50 px-3 py-2"
                  >
                    <p className="text-sm font-medium text-gray-900">{timelineStep.stage}</p>
                    <p className="text-xs text-gray-500">{formatDate(timelineStep.timestamp)}</p>
                    {timelineStep.actorName ? (
                      <p className="text-xs text-gray-600">Actor: {timelineStep.actorName}</p>
                    ) : null}
                    {timelineStep.notes ? (
                      <p className="text-xs text-gray-600">{timelineStep.notes}</p>
                    ) : null}
                  </li>
                ))}
              </ol>
            </div>
          )}
          {event.payload.gapAnalysis?.questions.length ? (
            <div className="mt-4 rounded-lg border border-orange-200 bg-orange-50 p-4">
              <p className="text-sm font-semibold text-orange-900">Gap Questions sent to Product Owner channel</p>
              <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm text-orange-900">
                {event.payload.gapAnalysis.questions.map((question) => (
                  <li key={`${question.relatedCriterion}-${question.questionText}`}>
                    {question.questionText}
                    {question.relatedCriterion && (
                      <span className="ml-1 text-xs text-orange-700">({question.relatedCriterion})</span>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
          {event.payload.poResponses ? (
            <div className="mt-4 rounded-lg border border-green-200 bg-green-50 p-4">
              <p className="text-sm font-semibold text-green-900">Product Owner Response</p>
              <p className="mt-2 whitespace-pre-wrap text-sm text-green-900">{event.payload.poResponses}</p>
              {event.payload.approvalResponderName && (
                <p className="mt-2 text-xs text-green-700">
                  Responded by {event.payload.approvalResponderName}
                </p>
              )}
            </div>
          ) : event.payload.poQuestions.length > 0 ? (
            <p className="mt-4 text-sm font-medium text-orange-700">Waiting for a Product Owner reply...</p>
          ) : null}
        </div>

        {/* Form Section */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          <form onSubmit={handleSubmit} className="space-y-6">
            {/* Action Radio Buttons */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-3">
                Decision
              </label>
              <div className="space-y-2">
                <label className="flex items-center">
                  <input
                    type="radio"
                    name="action"
                    value="approve"
                    checked={selectedAction === 'approve'}
                    onChange={() => setSelectedAction('approve')}
                    className="h-4 w-4 text-green-600 border-gray-300 focus:ring-green-500"
                    disabled={isSubmitting}
                  />
                  <span className="ml-2 text-sm text-gray-900">Approve</span>
                </label>
                <label className="flex items-center">
                  <input
                    type="radio"
                    name="action"
                    value="reject"
                    checked={selectedAction === 'reject'}
                    onChange={() => setSelectedAction('reject')}
                    className="h-4 w-4 text-red-600 border-gray-300 focus:ring-red-500"
                    disabled={isSubmitting}
                  />
                  <span className="ml-2 text-sm text-gray-900">Reject</span>
                </label>
                <label className="flex items-center">
                  <input
                    type="radio"
                    name="action"
                    value="modify"
                    checked={selectedAction === 'modify'}
                    onChange={() => setSelectedAction('modify')}
                    className="h-4 w-4 text-yellow-600 border-gray-300 focus:ring-yellow-500"
                    disabled={isSubmitting}
                  />
                  <span className="ml-2 text-sm text-gray-900">Modify (needs changes)</span>
                </label>
              </div>
            </div>

            {/* Responder Email */}
            <div>
              <label htmlFor="responderEmail" className="block text-sm font-medium text-gray-700 mb-1">
                Your ID (email or username) <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                id="responderEmail"
                value={responderEmail}
                onChange={(e) => setResponderEmail(e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500"
                placeholder="your.name@example.com or chat-username"
                required
                disabled={isSubmitting}
              />
            </div>

            {/* Comments */}
            <div>
              <label htmlFor="comments" className="block text-sm font-medium text-gray-700 mb-1">
                Comments <span className="text-red-500">*</span>
              </label>
              <textarea
                id="comments"
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                rows={4}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500"
                placeholder="Enter your review comments..."
                required
                disabled={isSubmitting}
              />
            </div>

            {/* Validation Error */}
            {validationError && (
              <div className="text-sm text-red-600 bg-red-50 px-3 py-2 rounded-md">
                {validationError}
              </div>
            )}

            {/* Action Buttons */}
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={isSubmitting}
                className={`flex-1 px-4 py-2 rounded-md font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${submitButtonClass}`}
              >
                {submitButtonText}
              </button>
              <button
                type="button"
                onClick={onClose}
                disabled={isSubmitting}
                className="px-4 py-2 border border-gray-300 rounded-md text-gray-700 bg-white hover:bg-gray-50 font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Cancel
              </button>
            </div>
          </form>
        </div>
      </div>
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
}

/**
 * EventTable — displays stop events in a structured table format
 */
function EventTable({
  events,
  showReviewButton,
  onReview,
  showReopenButton = false,
  onReopen,
  isReopening = false,
}: EventTableProps) {
  if (events.length === 0) {
    return (
      <div className="text-center py-8 text-gray-500">
        No events to display
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              ID
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Workflow
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Reason
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Created At
            </th>
            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Status
            </th>
            {(showReviewButton || showReopenButton) && (
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                Actions
              </th>
            )}
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {events.map((event) => (
            <tr key={event.id} className="hover:bg-gray-50">
              <td className="px-6 py-4 whitespace-nowrap text-sm font-mono text-gray-900" title={event.id}>
                {truncateId(event.id)}
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">
                {event.workflowName}
              </td>
              <td className="px-6 py-4 text-sm text-gray-900">
                <div>{event.reason}</div>
                {event.summary && <div className="mt-1 text-xs text-gray-500">{event.summary}</div>}
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                {formatDate(event.createdAt)}
              </td>
              <td className="px-6 py-4 whitespace-nowrap text-sm">
                <StatusBadge status={event.status} />
              </td>
              {(showReviewButton || showReopenButton) && (
                <td className="px-6 py-4 whitespace-nowrap text-sm">
                  <div className="flex items-center gap-2">
                    {showReviewButton ? (
                      <button
                        onClick={() => onReview(event)}
                        className="text-xs bg-blue-100 text-blue-800 px-3 py-1 rounded-md hover:bg-blue-200 transition-colors"
                      >
                        Review
                      </button>
                    ) : null}
                    {showReopenButton && event.status === 'rejected' && onReopen ? (
                      <button
                        onClick={() => void onReopen(event)}
                        disabled={isReopening}
                        className="text-xs bg-amber-100 text-amber-800 px-3 py-1 rounded-md hover:bg-amber-200 transition-colors disabled:opacity-50"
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

/**
 * StopEventQueue — main page component for managing workflow stop event approvals
 */
export default function StopEventQueue() {
  const [allEvents, setAllEvents] = useState<StopEvent[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<StopEvent | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isReopening, setIsReopening] = useState(false);

  const isPanelOpen = selectedEvent !== null;

  /**
   * fetchStopEventList — load all stop events from the API
   */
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

  /**
   * handleSubmitDecision — process approval or rejection decision for a stop event
   */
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

  /**
   * handleReviewEvent — open review panel for selected event
   */
  const handleReviewEvent = (event: StopEvent) => {
    setSelectedEvent(event);
  };

  /**
   * handleReopenEvent — returns a rejected event to pending review for another PO cycle.
   */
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

  /**
   * handleClosePanel — close review panel
   */
  const handleClosePanel = () => {
    if (!isSubmitting) {
      setSelectedEvent(null);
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
    <div className="p-6">
      <h1 className="text-2xl font-bold text-gray-900 mb-6">Stop Event Queue</h1>

      {/* Loading State */}
      {isLoading && (
        <div className="flex justify-center items-center py-12">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600"></div>
        </div>
      )}

      {/* Error State */}
      {errorMessage && (
        <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md mb-6">
          <strong className="font-semibold">Error:</strong> {errorMessage}
        </div>
      )}

      {/* Content */}
      {!isLoading && (
        <>
          {/* Pending Events Section */}
          <section className="mb-8">
            <h2 className="text-xl font-semibold text-gray-900 mb-4 flex items-center gap-2">
              Pending Events
              {hasPendingEvents && (
                <span className="inline-flex items-center justify-center px-2 py-1 text-xs font-bold leading-none text-white bg-orange-600 rounded-full">
                  {pendingEvents.length}
                </span>
              )}
            </h2>
            <div className="bg-white shadow-sm rounded-lg border border-gray-200">
              <EventTable
                events={pendingEvents}
                showReviewButton={true}
                onReview={handleReviewEvent}
              />
            </div>
          </section>

          {/* Resolved Events Section */}
          {hasResolvedEvents && (
            <section>
              <h2 className="text-xl font-semibold text-gray-900 mb-4">Resolved Events</h2>
              <div className="bg-white shadow-sm rounded-lg border border-gray-200">
                <EventTable
                  events={resolvedEvents}
                  showReviewButton={false}
                  onReview={handleReviewEvent}
                  showReopenButton={true}
                  onReopen={handleReopenEvent}
                  isReopening={isReopening}
                />
              </div>
            </section>
          )}
        </>
      )}

      {/* Review Panel */}
      {isPanelOpen && selectedEvent && (
        <ReviewPanel
          event={selectedEvent}
          onSubmit={handleSubmitDecision}
          onClose={handleClosePanel}
          isSubmitting={isSubmitting}
        />
      )}
    </div>
  );
}
