// Sub-view tab strip for a section. Rendered at the top of a multi-view section's page
// (e.g. Monitor's Overview / Pipeline / Metrics / Live). Views flagged requiresDevMode are
// hidden unless Dev Mode is on, preserving the console's existing gating after regrouping (FR-014).
import { NavLink } from 'react-router-dom';
import { useOptionalDevMode } from '../../contexts/DevModeContext';
import type { NavSection } from './navModel';

interface SectionNavProps {
  section: NavSection;
}

/** Renders a section's views as a horizontal tab strip; hides Dev-Mode-only views when off. */
export default function SectionNav({ section }: SectionNavProps) {
  const { enabled: isDevModeEnabled } = useOptionalDevMode();
  const visibleViews = section.views.filter(
    (view) => !view.requiresDevMode || isDevModeEnabled,
  );

  // A single-view section has no meaningful sub-tabs.
  if (visibleViews.length <= 1) {
    return null;
  }

  return (
    <nav aria-label={`${section.label} views`} className="flex flex-wrap gap-1 border-b border-gray-200 dark:border-gray-800 mb-5">
      {visibleViews.map((view) => (
        <NavLink
          key={view.id}
          to={view.path}
          end
          className={({ isActive }) =>
            [
              'px-3 py-2 text-sm font-medium rounded-t-lg border-b-2 -mb-px transition-colors',
              isActive
                ? 'border-cyan-400 text-cyan-500 dark:text-cyan-400'
                : 'border-transparent text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-100',
            ].join(' ')
          }
        >
          {view.label}
        </NavLink>
      ))}
    </nav>
  );
}
