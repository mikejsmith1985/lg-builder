// FlowbotSpotlight — dims the entire page behind the assistant during onboarding.
//
// Sits at z-40 (above the sidebar at z-30, below the assistant at z-50) so the chat panel
// appears to float above a darkened app — the same visual effect as a guided tour.
// Clicking anywhere on the dim area is equivalent to "Skip for now".

import { useChat } from '../../contexts/ChatContext';

export default function FlowbotSpotlight() {
  const { dockMode, isOnboarding, completeOnboarding } = useChat();

  // Only active while the onboarding form is showing AND Flowbot is visible.
  if (!isOnboarding || dockMode === 'closed') return null;

  return (
    <div
      className="fixed inset-0 z-40 bg-gray-950/75"
      style={{ animation: 'spotlightIn 0.45s ease-out both' }}
      onClick={() => completeOnboarding()}
      aria-hidden="true"
    />
  );
}
