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
 * TabBar — renders a row of clickable tab buttons with active state styling.
 * The active tab is underlined and highlighted in blue; inactive tabs are gray.
 */
export default function TabBar({ tabs, activeTabId, onTabChange }: TabBarProps) {
  return (
    <div className="border-b border-gray-200 mb-6">
      <nav className="-mb-px flex space-x-6" aria-label="Tabs">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => !isActive && onTabChange(tab.id)}
              aria-selected={isActive}
              role="tab"
              className={`
                whitespace-nowrap py-3 px-1 border-b-2 font-medium text-sm transition-colors
                ${isActive
                  ? 'border-blue-500 text-blue-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
                }
              `}
            >
              {tab.label}
            </button>
          );
        })}
      </nav>
    </div>
  );
}
