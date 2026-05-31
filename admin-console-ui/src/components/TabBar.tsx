// TabBar — reusable horizontal tab navigation bar.
// Used in WatcherManager (ServiceNow / Jira / Runner) and WorkflowEditor (Validation Rules / Gap Analysis).

interface Tab {
  id: string;
  label: string;
}

interface TabBarProps {
  /** List of tabs to render — each must have a unique id and a display label */
  tabs: Tab[];
  /** The id of the currently active tab */
  activeTabId: string;
  /** Called when the user clicks a different tab */
  onTabChange: (tabId: string) => void;
}

/**
 * TabBar — renders a row of pill-style tab buttons with active state styling.
 * Active tab has a cyan accent; inactive tabs are muted gray.
 */
export default function TabBar({ tabs, activeTabId, onTabChange }: TabBarProps) {
  return (
    <div className="flex items-center gap-1 p-1 bg-gray-900 border border-gray-800 rounded-xl mb-6 flex-wrap">
      {tabs.map((tab) => {
        const isActive = tab.id === activeTabId;
        return (
          <button
            key={tab.id}
            type="button"
            onClick={() => !isActive && onTabChange(tab.id)}
            aria-selected={isActive}
            role="tab"
            className={[
              'whitespace-nowrap py-1.5 px-4 rounded-lg text-sm font-medium transition-all duration-150',
              isActive
                ? 'bg-cyan-500/10 text-cyan-400 border border-cyan-500/30 shadow-sm'
                : 'text-gray-400 hover:text-gray-200 hover:bg-gray-800 border border-transparent',
            ].join(' ')}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
