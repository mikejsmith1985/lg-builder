import React from 'react';
interface DarkSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {}
export function DarkSelect({ className, children, ...props }: DarkSelectProps) {
  return (
    <select
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm appearance-none bg-white border border-gray-300 text-gray-900 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500 disabled:opacity-50 ${className ?? ''}`}
    >
      {children}
    </select>
  );
}
