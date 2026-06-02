// TemplateGallery — one-click, pre-built workflow configurations.
// Shown at the top of the Workflow Builder so operators can start from a ready-made
// template (SDLC, ITSM, BPA, Customer Service) instead of configuring every field by
// hand. Selecting a template applies it server-side — preserving the operator's existing
// credentials — and hands the merged configuration back so the builder refreshes instantly.

import React, { useEffect, useState } from 'react';
import { getWorkflowTemplates, applyWorkflowTemplate } from '../api/client';
import type { AdminConsoleConfig, WorkflowTemplate } from '../types';

interface TemplateGalleryProps {
  /** Called with the merged configuration after a template is applied successfully. */
  onTemplateApplied: (config: AdminConsoleConfig, template: WorkflowTemplate) => void;
  /** Called when the operator chooses to build a workflow from scratch instead. */
  onStartFromScratch: () => void;
}

// Sentinel for the "All" category filter pill (no real category uses this value).
const ALL_CATEGORIES = '__all__';

function TemplateCard({
  template,
  isApplying,
  isDisabled,
  onUse,
}: {
  template: WorkflowTemplate;
  isApplying: boolean;
  isDisabled: boolean;
  onUse: () => void;
}) {
  return (
    <div className="flex flex-col bg-gray-800/40 border border-gray-700 rounded-xl p-4 hover:border-cyan-500/50 transition-colors">
      <div className="flex items-start gap-3">
        <span className="text-2xl leading-none" aria-hidden="true">{template.icon}</span>
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-gray-100 truncate">{template.name}</h3>
          <span className="inline-block mt-1 text-[10px] uppercase tracking-wide text-cyan-300/80 bg-cyan-500/10 px-2 py-0.5 rounded">
            {template.category}
          </span>
        </div>
      </div>
      <p className="text-xs text-gray-400 mt-3 flex-1">{template.description}</p>
      <button
        type="button"
        onClick={onUse}
        disabled={isDisabled}
        className="mt-4 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all duration-150
          bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 disabled:cursor-not-allowed"
      >
        {isApplying ? 'Applying…' : 'Use this template'}
      </button>
    </div>
  );
}

export default function TemplateGallery({ onTemplateApplied, onStartFromScratch }: TemplateGalleryProps) {
  const [templates, setTemplates] = useState<WorkflowTemplate[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [applyingTemplateId, setApplyingTemplateId] = useState<string | null>(null);
  const [applyErrorMessage, setApplyErrorMessage] = useState<string | null>(null);
  const [appliedTemplate, setAppliedTemplate] = useState<WorkflowTemplate | null>(null);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeCategory, setActiveCategory] = useState<string>(ALL_CATEGORIES);

  useEffect(() => {
    (async () => {
      setIsLoading(true);
      try {
        setTemplates(await getWorkflowTemplates());
      } catch {
        // A failed template load should never block the Workflow Builder — the operator
        // can still configure manually, so we simply render no gallery.
        setTemplates([]);
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const handleUseTemplate = async (template: WorkflowTemplate) => {
    setApplyingTemplateId(template.templateId);
    setApplyErrorMessage(null);
    try {
      const mergedConfig = await applyWorkflowTemplate(template.templateId);
      onTemplateApplied(mergedConfig, template);
      setAppliedTemplate(template);
      setIsCollapsed(true);
    } catch (applyError) {
      setApplyErrorMessage(
        applyError instanceof Error ? applyError.message : 'Failed to apply template.',
      );
    } finally {
      setApplyingTemplateId(null);
    }
  };

  // Render nothing while loading the first time, and nothing at all when there are no
  // templates to offer — keeping the Workflow Builder uncluttered in that case.
  if (isLoading) {
    return (
      <div className="h-20 bg-gray-800/40 border border-gray-700 rounded-xl animate-pulse" />
    );
  }
  if (templates.length === 0) {
    return null;
  }

  // Collapsed summary bar shown after a template has been applied.
  if (isCollapsed && appliedTemplate) {
    return (
      <div className="flex items-center justify-between bg-gray-800/40 border border-gray-700 rounded-xl px-4 py-3">
        <span className="text-sm text-gray-200">
          <span className="mr-2" aria-hidden="true">{appliedTemplate.icon}</span>
          Template: <span className="font-semibold text-gray-50">{appliedTemplate.name}</span>
          <span className="text-emerald-400 ml-2">✓</span>
        </span>
        <button
          type="button"
          onClick={() => setIsCollapsed(false)}
          className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 transition-colors"
        >
          Change
        </button>
      </div>
    );
  }

  const categories = Array.from(new Set(templates.map((template) => template.category)));
  const visibleTemplates =
    activeCategory === ALL_CATEGORIES
      ? templates
      : templates.filter((template) => template.category === activeCategory);

  return (
    <div className="bg-gray-800/20 border border-gray-700 rounded-xl p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-gray-100">Start from a template</h2>
          <p className="text-xs text-gray-400 mt-0.5">
            Pick a ready-made workflow, then customize it below. Your connection credentials are preserved.
          </p>
        </div>
        <button
          type="button"
          onClick={onStartFromScratch}
          className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 transition-colors whitespace-nowrap"
        >
          Start from scratch
        </button>
      </div>

      {/* Category filter pills */}
      <div className="flex flex-wrap gap-2">
        <FilterPill
          label="All"
          isActive={activeCategory === ALL_CATEGORIES}
          onClick={() => setActiveCategory(ALL_CATEGORIES)}
        />
        {categories.map((category) => (
          <FilterPill
            key={category}
            label={category}
            isActive={activeCategory === category}
            onClick={() => setActiveCategory(category)}
          />
        ))}
      </div>

      {applyErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-2 rounded-lg text-xs">
          {applyErrorMessage}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {visibleTemplates.map((template) => (
          <TemplateCard
            key={template.templateId}
            template={template}
            isApplying={applyingTemplateId === template.templateId}
            isDisabled={applyingTemplateId !== null}
            onUse={() => handleUseTemplate(template)}
          />
        ))}
      </div>
    </div>
  );
}

function FilterPill({
  label,
  isActive,
  onClick,
}: {
  label: string;
  isActive: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`text-xs px-3 py-1 rounded-full border transition-colors ${
        isActive
          ? 'bg-cyan-500 text-gray-950 border-cyan-500 font-semibold'
          : 'bg-gray-800 text-gray-300 border-gray-700 hover:bg-gray-700'
      }`}
    >
      {label}
    </button>
  );
}
