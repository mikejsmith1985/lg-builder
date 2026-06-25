// Invariant tests for the declarative nav model — the contract that keeps the IA coherent:
// a small set of grouped sections, every destination with a distinct purpose, AI in exactly
// one home, no "Runtime" tab, and every old route mapped (FR-001/006/007/011/012/017).
import { describe, it, expect } from 'vitest';
import { NAV_SECTIONS, ROUTE_REDIRECTS, isSingleView } from './navModel';
import AiSettings from '../../pages/AiSettings';

const allViews = NAV_SECTIONS.flatMap((section) => section.views);

describe('nav model — section structure', () => {
  it('INV-1: has 5 primary destinations (4 multi-view + Review Queue), never the old flat 13', () => {
    expect(NAV_SECTIONS).toHaveLength(5);
    const multiView = NAV_SECTIONS.filter((s) => !isSingleView(s));
    const singleView = NAV_SECTIONS.filter((s) => isSingleView(s));
    expect(multiView.map((s) => s.id).sort()).toEqual(
      ['automation', 'configuration', 'monitor', 'repos-apps'],
    );
    expect(singleView.map((s) => s.id)).toEqual(['review-queue']);
  });

  it('every defaultViewId references one of the section views', () => {
    for (const section of NAV_SECTIONS) {
      expect(section.views.some((v) => v.id === section.defaultViewId)).toBe(true);
    }
  });

  it('INV-2: every view has a unique, distinct primary purpose', () => {
    const purposes = allViews.map((v) => v.purpose);
    expect(new Set(purposes).size).toBe(purposes.length);
  });

  it('every view path is unique and prefixed by its section basePath', () => {
    const paths = allViews.map((v) => v.path);
    expect(new Set(paths).size).toBe(paths.length);
    for (const section of NAV_SECTIONS) {
      if (isSingleView(section)) {
        expect(section.views[0].path).toBe(section.basePath);
      } else {
        for (const view of section.views) {
          expect(view.path.startsWith(`${section.basePath}/`)).toBe(true);
        }
      }
    }
  });
});

describe('nav model — no setting has two homes (FR-006) and no Runtime (FR-007)', () => {
  it('INV-3: AI/LLM settings live in exactly one view — /configuration/ai', () => {
    const aiViews = allViews.filter((v) => v.Component === AiSettings);
    expect(aiViews).toHaveLength(1);
    expect(aiViews[0].path).toBe('/configuration/ai');
  });

  it('INV-7: there is no "Runtime" destination, and Policy lives under Automation', () => {
    const labels = [...NAV_SECTIONS.map((s) => s.label), ...allViews.map((v) => v.label)];
    expect(labels).not.toContain('Runtime');
    expect(allViews.some((v) => v.path === '/automation/policy')).toBe(true);
  });
});

describe('nav model — backward-compatible routes (FR-012)', () => {
  const validTargets = new Set([...allViews.map((v) => v.path), '/review-queue', '/monitor/pipeline']);

  it('INV-4: every legacy path maps to a real destination', () => {
    const legacyPaths = [
      '/pipeline', '/observability', '/live', '/runtime', '/workflows', '/agents',
      '/watchers', '/routes', '/test-repo', '/apps', '/approvals',
      '/build-pipeline', '/production-pipeline',
    ];
    const mapped = new Map(ROUTE_REDIRECTS.map((r) => [r.from, r.to]));
    for (const legacy of legacyPaths) {
      expect(mapped.has(legacy)).toBe(true);
      expect(validTargets.has(mapped.get(legacy)!)).toBe(true);
    }
  });

  it('the dissolved Runtime path redirects to the Policy view, not a second AI home', () => {
    const runtime = ROUTE_REDIRECTS.find((r) => r.from === '/runtime');
    expect(runtime?.to).toBe('/automation/policy');
  });
});
