// ValidationStepCard — locked second pipeline step; configures DoR AI prompts, thresholds, and keyword hints.

import React from 'react';
import type { ValidationConfig } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import TagListEditor from '../TagListEditor';
import { InfoTip } from '../Tooltip';

interface ValidationStepCardProps {
  validation: ValidationConfig;
  onChange: (config: ValidationConfig) => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
  isSaving: boolean;
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';
const textareaCls = `w-full px-3 py-2.5 rounded-lg text-sm font-mono leading-relaxed resize-y
  bg-white border border-gray-300 text-gray-900 placeholder-gray-400
  dark:bg-gray-900 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
  focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500 disabled:opacity-50`;

function setField<K extends keyof ValidationConfig>(
  prev: ValidationConfig, key: K, value: ValidationConfig[K],
): ValidationConfig {
  return { ...prev, [key]: value };
}

function KeywordSection({
  field, label, cfg, onChange, isSaving,
}: {
  field: 'businessValueKeywords' | 'userPersonaKeywords' | 'acceptanceCriteriaKeywords';
  label: string; cfg: ValidationConfig;
  onChange: (c: ValidationConfig) => void; isSaving: boolean;
}) {
  return (
    <div>
      <label className={labelCls}>{label}</label>
      <TagListEditor
        tags={cfg[field]}
        onChange={(updated) => onChange(setField(cfg, field, updated))}
        placeholder={`Add ${label.toLowerCase()} phrase...`}
        inputLabel={label}
        isDisabled={isSaving}
      />
    </div>
  );
}

export function ValidationStepCard({ validation, onChange, isExpanded, onToggleExpand, isSaving }: ValidationStepCardProps) {
  return (
    <StepCardShell
      stepId="validation" label="Validation" icon="✓" isLocked={true}
      isEnabled={true} isExpanded={isExpanded} onToggleExpand={onToggleExpand}
    >
      <div className="space-y-4">
        {/* AI Evaluation Prompt */}
        <div>
          <label className={`${labelCls} flex items-center gap-1`}>
            AI Evaluation Prompt
            <InfoTip tip="The instructions you give the AI for deciding if a ticket is ready to build. Think of it as a checklist you're handing to a smart reviewer — the more specific you are, the better the AI gets at spotting incomplete tickets." />
          </label>
          <textarea
            rows={7} value={validation.dorLlmPrompt} disabled={isSaving}
            className={textareaCls} spellCheck={false}
            placeholder="Enter the AI's DoR evaluation instruction..."
            onChange={(e) => onChange(setField(validation, 'dorLlmPrompt', e.target.value))}
          />
        </div>

        {/* Thresholds */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="val-min-words" className={`${labelCls} flex items-center gap-1`}>
              Min words before AI runs
              <InfoTip tip="Tickets shorter than this word count are rejected straight away without even asking the AI — they're too vague to bother. 20–30 words is a good starting point." />
            </label>
            <DarkInput
              id="val-min-words" type="number" min={5} max={500}
              value={validation.minWordsForLlm} disabled={isSaving}
              onChange={(e) => onChange(setField(validation, 'minWordsForLlm', parseInt(e.target.value, 10) || 0))}
            />
          </div>
          <div>
            <label htmlFor="val-max-q" className={`${labelCls} flex items-center gap-1`}>
              Max questions per ticket
              <InfoTip tip="If a ticket is missing information, the AI asks the requester follow-up questions. This sets the maximum number it will ask at once — keeps things from feeling overwhelming." />
            </label>
            <DarkInput
              id="val-max-q" type="number" min={1} max={10}
              value={validation.maxGapQuestions} disabled={isSaving}
              onChange={(e) => onChange(setField(validation, 'maxGapQuestions', parseInt(e.target.value, 10) || 0))}
            />
          </div>
        </div>

        {/* Gap Question Prompt */}
        <div>
          <label className={`${labelCls} flex items-center gap-1`}>
            Gap question prompt
            <InfoTip tip="Instructions for how the AI should write its follow-up questions when a ticket is missing information. You can tell it to be friendly, concise, or to focus on specific things." />
          </label>
          <textarea
            rows={5} value={validation.gapQuestionPrompt} disabled={isSaving}
            className={textareaCls} spellCheck={false}
            placeholder="Enter the gap question generation instruction..."
            onChange={(e) => onChange(setField(validation, 'gapQuestionPrompt', e.target.value))}
          />
        </div>

        {/* Keyword Hints */}
        <div className="space-y-3 pt-1">
          <p className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1">
            Keyword Hints
            <InfoTip tip="Words and phrases that help the AI spot whether key parts of the ticket are present. You don't need to be exhaustive — just add the terms your team actually uses." />
          </p>
          <div>
            <p className={`${labelCls} flex items-center gap-1`}>
              Business value keywords
              <InfoTip tip="Words that signal the ticket explains WHY this work matters — e.g. 'revenue', 'customer', 'compliance'. If none of these appear, the AI knows to ask about the business case." />
            </p>
            <KeywordSection field="businessValueKeywords" label="Business Value"
              cfg={validation} onChange={onChange} isSaving={isSaving} />
          </div>
          <div>
            <p className={`${labelCls} flex items-center gap-1`}>
              User persona keywords
              <InfoTip tip="Words that identify WHO benefits from this work — e.g. 'customer', 'admin', 'end user'. Helps the AI check whether the ticket says who it's for." />
            </p>
            <KeywordSection field="userPersonaKeywords" label="User Persona"
              cfg={validation} onChange={onChange} isSaving={isSaving} />
          </div>
          <div>
            <p className={`${labelCls} flex items-center gap-1`}>
              Acceptance criteria keywords
              <InfoTip tip="Words that signal the ticket defines what 'done' looks like — e.g. 'should', 'must', 'acceptance criteria', 'given/when/then'. If missing, the AI asks the requester to define success." />
            </p>
            <KeywordSection field="acceptanceCriteriaKeywords" label="Acceptance Criteria"
              cfg={validation} onChange={onChange} isSaving={isSaving} />
          </div>
        </div>
      </div>
    </StepCardShell>
  );
}
