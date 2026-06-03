// UserSelector — shown in Flowbot before the onboarding form.
// Each team member selects themselves so their LLM key is stored and loaded per-person.
// Works on the honour system — no password required; this is a POC on a shared URL.

import { useChat, TEAM_MEMBERS, loadUserConfig } from '../../contexts/ChatContext';

const MEMBER_COLORS: Record<string, string> = {
  Chuck:  'from-violet-500  to-purple-600',
  Daniel: 'from-cyan-500    to-blue-600',
  John:   'from-emerald-500 to-teal-600',
  Mike:   'from-orange-500  to-amber-600',
};

export default function UserSelector() {
  const { selectUser } = useChat();

  return (
    <div className="space-y-4">
      <div>
        <p className="text-gray-100 font-semibold text-base">Who are you?</p>
        <p className="text-gray-400 text-sm mt-1">
          Select your name to load your personal AI key. Each person's key is saved in
          your browser — you only need to set it up once.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3">
        {TEAM_MEMBERS.map((name) => {
          const hasStoredConfig = loadUserConfig(name) !== null;
          return (
            <button
              key={name}
              type="button"
              onClick={() => void selectUser(name)}
              className="flex flex-col items-center gap-2 p-4 rounded-xl border border-gray-700 hover:border-cyan-500/50 hover:bg-gray-800/60 transition-all group"
            >
              <div
                className={`w-12 h-12 rounded-full bg-gradient-to-br ${MEMBER_COLORS[name] ?? 'from-gray-500 to-gray-600'} flex items-center justify-center text-white font-bold text-xl shadow-lg`}
              >
                {name[0]}
              </div>
              <span className="text-sm font-semibold text-gray-200 group-hover:text-white transition-colors">
                {name}
              </span>
              {hasStoredConfig ? (
                <span className="text-[10px] text-emerald-400">✓ key stored</span>
              ) : (
                <span className="text-[10px] text-gray-600">no key yet</span>
              )}
            </button>
          );
        })}
      </div>

      <p className="text-[11px] text-gray-600 text-center pt-1">
        Your key is saved only in this browser. Switching browsers or devices requires
        re-entering it once.
      </p>
    </div>
  );
}
