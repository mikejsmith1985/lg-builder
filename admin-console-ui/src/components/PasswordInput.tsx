// PasswordInput — text input with show/hide toggle for sensitive credential fields.
// Used for password, API token, and webhook secret fields throughout the config forms.

import React, { useState } from 'react';

interface PasswordInputProps {
  /** HTML id used to associate the label with the input */
  id: string;
  /** Current value of the field */
  value: string;
  /** Called whenever the user edits the field */
  onChange: (event: React.ChangeEvent<HTMLInputElement>) => void;
  /** Placeholder text shown when the field is empty */
  placeholder?: string;
  /** Whether the field must be filled before form submission */
  isRequired?: boolean;
  /** Prevents editing when true */
  isDisabled?: boolean;
  /** Additional CSS classes to apply to the input wrapper */
  className?: string;
  /** Accessible name for the toggle button (screen readers) */
  toggleLabel?: string;
}

/**
 * PasswordInput — renders a password-style input field with an inline show/hide
 * toggle button (eye icon). When revealed, the input type switches to "text".
 */
export default function PasswordInput({
  id,
  value,
  onChange,
  placeholder = '••••••••',
  isRequired = false,
  isDisabled = false,
  className = '',
  toggleLabel = 'Toggle password visibility',
}: PasswordInputProps) {
  const [isRevealed, setIsRevealed] = useState(false);

  const handleToggleReveal = () => {
    setIsRevealed((previousState) => !previousState);
  };

  return (
    <div className={`relative ${className}`}>
      <input
        id={id}
        type={isRevealed ? 'text' : 'password'}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        required={isRequired}
        disabled={isDisabled}
        className="w-full px-3 py-2 pr-10 rounded-lg text-sm
          bg-white border border-gray-300 text-gray-900 placeholder-gray-400
          dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
          focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
          disabled:opacity-50 disabled:cursor-not-allowed"
      />
      <button
        type="button"
        onClick={handleToggleReveal}
        disabled={isDisabled}
        aria-label={toggleLabel}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 disabled:opacity-50"
      >
        {isRevealed ? (
          // Eye-slash icon (hide)
          <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
            <path fillRule="evenodd" d="M3.28 2.22a.75.75 0 00-1.06 1.06l14.5 14.5a.75.75 0 101.06-1.06l-1.745-1.745a10.029 10.029 0 003.3-4.38 1.651 1.651 0 000-1.185A10.004 10.004 0 009.999 3a9.956 9.956 0 00-4.744 1.194L3.28 2.22zM7.752 6.69l1.092 1.092a2.5 2.5 0 013.374 3.373l1.091 1.092a4 4 0 00-5.557-5.557z" clipRule="evenodd" />
            <path d="M10.748 13.93l2.523 2.523a9.987 9.987 0 01-3.27.547c-4.258 0-7.894-2.66-9.337-6.41a1.651 1.651 0 010-1.186A10.007 10.007 0 012.839 6.02L6.07 9.252a4 4 0 004.678 4.678z" />
          </svg>
        ) : (
          // Eye icon (show)
          <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
            <path d="M10 12a2 2 0 100-4 2 2 0 000 4z" />
            <path fillRule="evenodd" d="M.458 10C1.732 5.943 5.522 3 10 3s8.268 2.943 9.542 7c-1.274 4.057-5.064 7-9.542 7S1.732 14.057.458 10zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clipRule="evenodd" />
          </svg>
        )}
      </button>
    </div>
  );
}
