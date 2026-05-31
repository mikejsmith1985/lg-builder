// TagListEditor — reusable chip-based tag list with add/remove capability.
// Used for keyword lists (business value, user persona, etc.) and Jira auto-labels.

import React, { useState } from 'react';

interface TagListEditorProps {
  /** The current list of tag strings to display */
  tags: string[];
  /** Called whenever the list changes (tag added or removed) */
  onChange: (updatedTags: string[]) => void;
  /** Placeholder text for the add-new-tag input field */
  placeholder?: string;
  /** Disables all interactions when true */
  isDisabled?: boolean;
  /** Accessible label for the input (used by screen readers and tests) */
  inputLabel?: string;
}

/**
 * TagListEditor — displays string tags as removable chips and provides an input
 * to add new tags. Prevents duplicate entries (case-insensitive) and trims whitespace.
 */
export default function TagListEditor({
  tags,
  onChange,
  placeholder = 'Add a tag...',
  isDisabled = false,
  inputLabel = 'New tag',
}: TagListEditorProps) {
  const [newTagText, setNewTagText] = useState('');

  /** Adds the current input value as a new tag if it is non-empty and not a duplicate */
  const handleAddTag = () => {
    const trimmedTag = newTagText.trim();
    const isDuplicate = tags.some(
      (existingTag) => existingTag.toLowerCase() === trimmedTag.toLowerCase()
    );

    if (!trimmedTag || isDuplicate) {
      return;
    }

    onChange([...tags, trimmedTag]);
    setNewTagText('');
  };

  /** Removes the tag at the given index from the list */
  const handleRemoveTag = (indexToRemove: number) => {
    onChange(tags.filter((_, tagIndex) => tagIndex !== indexToRemove));
  };

  /** Allows submitting with the Enter key for faster keyboard-driven editing */
  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      handleAddTag();
    }
  };

  return (
    <div className="space-y-2">
      {/* Chip list */}
      {tags.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {tags.map((tag, tagIndex) => (
            <span
              key={`${tag}-${tagIndex}`}
              className="inline-flex items-center gap-1 px-2.5 py-1 text-sm rounded-full border
              bg-blue-50 text-blue-700 border-blue-200
              dark:bg-cyan-500/10 dark:text-cyan-300 dark:border-cyan-500/20"
            >
              {tag}
              {!isDisabled && (
                <button
                  type="button"
                  onClick={() => handleRemoveTag(tagIndex)}
                  aria-label={`Remove ${tag}`}
                  className="ml-0.5 font-bold leading-none text-blue-500 hover:text-blue-800 dark:text-cyan-400 dark:hover:text-cyan-200"
                >
                  ×
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      {/* Add tag input */}
      {!isDisabled && (
        <div className="flex gap-2">
          <input
            type="text"
            value={newTagText}
            onChange={(event) => setNewTagText(event.target.value)}
            onKeyDown={handleKeyDown}
            aria-label={inputLabel}
            placeholder={placeholder}
            className="flex-1 px-3 py-1.5 text-sm rounded-md
              bg-white border border-gray-300 text-gray-900 placeholder-gray-400
              dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
              focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500"
          />
          <button
            type="button"
            onClick={handleAddTag}
            disabled={!newTagText.trim()}
            className="px-3 py-1.5 text-sm font-medium rounded-md disabled:opacity-50
              bg-gray-100 text-gray-700 hover:bg-gray-200
              dark:bg-gray-700 dark:text-gray-200 dark:hover:bg-gray-600"
          >
            Add
          </button>
        </div>
      )}

      {tags.length === 0 && isDisabled && (
        <p className="text-sm text-gray-400 italic">No tags configured</p>
      )}
    </div>
  );
}
