// Configuration → AI page — the single home for AI/LLM settings (provider, model, key,
// system prompt, temperature). It hosts the shared AiSettingsPanel, which loads and saves
// itself (read-modify-write with the __KEY_STORED__ sentinel). This is the only place the
// panel is mounted: it was removed from the Runtime page (now dissolved) and from the
// WatcherManager "AI" tab, so AI settings have exactly one home (FR-006).
import AiSettingsPanel from '../components/config/AiSettingsPanel';

/** Dedicated AI/LLM settings view under Configuration. */
export default function AiSettings() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">AI Settings</h1>
        <p className="text-sm text-gray-400 mt-1">
          Configure the AI provider, model, credential, and system prompt that power the agents.
          This is the single place these settings live.
        </p>
      </div>
      <AiSettingsPanel />
    </div>
  );
}
