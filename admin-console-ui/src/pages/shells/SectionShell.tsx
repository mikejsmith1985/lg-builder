// Generic section shell — renders a section's sub-view tab strip (SectionNav) above the
// active view (React Router <Outlet/>). One shell drives every multi-view section from the
// nav model, so there is no per-section shell to maintain.
import { Outlet } from 'react-router-dom';
import SectionNav from '../../components/nav/SectionNav';
import type { NavSection } from '../../components/nav/navModel';

interface SectionShellProps {
  section: NavSection;
}

/** Wraps a section's views with their tab strip; the active view renders in the outlet. */
export default function SectionShell({ section }: SectionShellProps) {
  return (
    <div>
      <SectionNav section={section} />
      <Outlet />
    </div>
  );
}
