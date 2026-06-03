// FlowbotSetup — inline first-run provider/model/key form shown inside the chat panel.
//
// Onboarding is chat-first: instead of a full-screen wizard, Flowbot walks the operator
// through connecting an AI provider right in the chat. The model list is fetched live from
// the chosen provider using the just-entered key (no hardcoded model names), then the key is
// saved and verified before handing control back to normal chat.

import { useState } from 'react';
import { getAvailableModels, configureLlmSetup, testLlmConnection } from '../../api/client';
import PasswordInput from '../PasswordInput';
import type { UserConfig } from '../../contexts/ChatContext';

const PROVIDERS = [
  { id: 'anthropic', label: 'Anthropic' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'gemini', label: 'Gemini' },
] as const;

const FIELD_CLS =
  'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500';

export default function FlowbotSetup({ onComplete }: { onComplete: (config?: UserConfig) => void }) {
  const [provider, setProvider] = useState<string>('anthropic');
  const [apiKey, setApiKey] = useState('');
  const [models, setModels] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState('');
  const [isLoadingModels, setIsLoadingModels] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');

  const handleProviderChange = (providerId: string) => {
    setProvider(providerId);
    setModels([]);
    setSelectedModel('');
    setErrorMessage('');
  };

  // Step 1: use the entered key to fetch the provider's live model list.
  const handleLoadModels = async () => {
    if (!apiKey.trim()) {
      setErrorMessage('Enter your API key first.');
      return;
    }
    setIsLoadingModels(true);
    setErrorMessage('');
    const { models: liveModels, errorMessage: loadError } = await getAvailableModels(provider, apiKey.trim());
    setIsLoadingModels(false);
    if (loadError || liveModels.length === 0) {
      setModels([]);
      setErrorMessage(loadError || 'No models returned — double-check your API key.');
      return;
    }
    setModels(liveModels);
    setSelectedModel(liveModels[0]);
  };

  // Step 2: save the selection and verify it works before completing onboarding.
  const handleConnect = async () => {
    if (!selectedModel) {
      setErrorMessage('Pick a model first.');
      return;
    }
    setIsConnecting(true);
    setErrorMessage('');
    try {
      await configureLlmSetup(provider, selectedModel, apiKey.trim());
      const result = await testLlmConnection(provider, selectedModel, apiKey.trim());
      if (!result.success) {
        throw new Error(result.message || 'Connection test did not succeed.');
      }
      // Pass raw key as keyB64 — ChatContext will btoa() it before saving.
      onComplete({ provider, model: selectedModel, keyB64: apiKey.trim() });
    } catch (connectError) {
      setErrorMessage(connectError instanceof Error ? connectError.message : 'Could not connect.');
    } finally {
      setIsConnecting(false);
    }
  };

  return (
    <div className="rounded-xl border border-gray-700 bg-gray-800/40 p-4 space-y-3">
      <div>
        <label className="block text-xs font-medium text-gray-400 mb-1.5">AI provider</label>
        <div className="flex gap-2">
          {PROVIDERS.map((providerOption) => (
            <button
              key={providerOption.id}
              type="button"
              onClick={() => handleProviderChange(providerOption.id)}
              disabled={isLoadingModels || isConnecting}
              className={`flex-1 py-1.5 px-2 rounded-lg text-xs font-medium border transition-colors disabled:opacity-50 ${
                provider === providerOption.id
                  ? 'bg-cyan-500/10 border-cyan-500 text-cyan-300'
                  : 'bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600'
              }`}
            >
              {providerOption.label}
            </button>
          ))}
        </div>
      </div>

      <div>
        <label className="block text-xs font-medium text-gray-400 mb-1.5">API key</label>
        <div className="flex gap-2">
          <PasswordInput
            id="flowbot-api-key"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="Paste your key"
            className={FIELD_CLS}
          />
          <button
            type="button"
            onClick={() => void handleLoadModels()}
            disabled={isLoadingModels || isConnecting || !apiKey.trim()}
            className="whitespace-nowrap px-3 py-2 rounded-lg text-xs font-semibold bg-gray-700 hover:bg-gray-600 text-gray-100 disabled:opacity-50"
          >
            {isLoadingModels ? 'Loading…' : 'Load models'}
          </button>
        </div>
      </div>

      {models.length > 0 && (
        <div>
          <label className="block text-xs font-medium text-gray-400 mb-1.5">Model</label>
          <select
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            disabled={isConnecting}
            className={FIELD_CLS}
          >
            {models.map((modelName) => (
              <option key={modelName} value={modelName}>
                {modelName}
              </option>
            ))}
          </select>
        </div>
      )}

      {errorMessage && (
        <div className="text-xs text-rose-400 bg-rose-400/10 border border-rose-400/30 px-3 py-2 rounded-lg">
          {errorMessage}
        </div>
      )}

      {models.length > 0 && (
        <button
          type="button"
          onClick={() => void handleConnect()}
          disabled={isConnecting || !selectedModel}
          className="w-full px-4 py-2 rounded-lg text-sm font-semibold bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 transition-colors"
        >
          {isConnecting ? 'Connecting…' : 'Connect & start'}
        </button>
      )}
    </div>
  );
}
