// UserGuide page — renders the admin console capabilities & user manual in-app so operators
// (and reviewers) can find it without leaving the console. The manual is the same markdown file
// kept in the repo (src/content/admin-console-guide.md); it is bundled at build time via Vite's
// `?raw` import and rendered with react-markdown (+ GitHub-flavored-markdown for tables).
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import guideMarkdown from '../content/admin-console-guide.md?raw';
import { ArchitectureInfo } from '../components/ArchitectureInfo';

// Tailwind-styled element overrides so the rendered manual matches the console's look in both
// light and dark themes (the app has no markdown/typography plugin, so we style elements here).
const markdownComponents = {
  h1: (props: any) => (
    <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 mt-2 mb-4" {...props} />
  ),
  h2: (props: any) => (
    <h2 className="text-xl font-semibold text-gray-900 dark:text-gray-100 mt-8 mb-3 pb-1 border-b border-gray-200 dark:border-gray-800" {...props} />
  ),
  h3: (props: any) => (
    <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-200 mt-6 mb-2" {...props} />
  ),
  h4: (props: any) => (
    <h4 className="text-base font-semibold text-gray-800 dark:text-gray-200 mt-4 mb-2" {...props} />
  ),
  p: (props: any) => (
    <p className="text-sm leading-relaxed text-gray-700 dark:text-gray-300 my-3" {...props} />
  ),
  ul: (props: any) => (
    <ul className="list-disc pl-6 my-3 space-y-1 text-sm text-gray-700 dark:text-gray-300" {...props} />
  ),
  ol: (props: any) => (
    <ol className="list-decimal pl-6 my-3 space-y-1 text-sm text-gray-700 dark:text-gray-300" {...props} />
  ),
  li: (props: any) => <li className="leading-relaxed" {...props} />,
  a: (props: any) => (
    <a className="text-cyan-600 dark:text-cyan-400 hover:underline" target="_blank" rel="noreferrer" {...props} />
  ),
  strong: (props: any) => <strong className="font-semibold text-gray-900 dark:text-gray-100" {...props} />,
  hr: () => <hr className="my-6 border-gray-200 dark:border-gray-800" />,
  blockquote: (props: any) => (
    <blockquote className="border-l-4 border-cyan-400/60 pl-4 my-4 italic text-gray-600 dark:text-gray-400" {...props} />
  ),
  // react-markdown v9 no longer passes an `inline` prop, so distinguish a fenced block (has a
  // `language-*` class or spans multiple lines) from inline code by inspecting the content.
  code: ({ className, children, ...props }: any) => {
    const isBlock = /language-/.test(className || '') || String(children ?? '').includes('\n');
    return isBlock ? (
      <code className={`block font-mono text-[0.8125rem] leading-relaxed ${className ?? ''}`} {...props}>
        {children}
      </code>
    ) : (
      <code className="px-1.5 py-0.5 rounded bg-gray-100 dark:bg-gray-800 text-cyan-700 dark:text-cyan-300 text-[0.8125rem] font-mono" {...props}>
        {children}
      </code>
    );
  },
  pre: (props: any) => (
    <pre className="my-4 p-4 rounded-lg bg-gray-900 dark:bg-black/60 text-gray-100 overflow-x-auto border border-gray-200 dark:border-gray-800" {...props} />
  ),
  table: (props: any) => (
    <div className="my-4 overflow-x-auto">
      <table className="min-w-full text-sm border border-gray-200 dark:border-gray-800 rounded-lg" {...props} />
    </div>
  ),
  thead: (props: any) => <thead className="bg-gray-100 dark:bg-gray-800/60" {...props} />,
  th: (props: any) => (
    <th className="px-3 py-2 text-left font-semibold text-gray-800 dark:text-gray-200 border-b border-gray-200 dark:border-gray-800" {...props} />
  ),
  td: (props: any) => (
    <td className="px-3 py-2 align-top text-gray-700 dark:text-gray-300 border-b border-gray-100 dark:border-gray-800/60" {...props} />
  ),
};

/** Renders the admin console user manual from the bundled markdown source. */
export default function UserGuide() {
  return (
    <div className="max-w-4xl mx-auto">
      <div className="flex justify-end mb-2">
        <ArchitectureInfo page="guide" />
      </div>
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6 sm:p-8 shadow-lg shadow-black/10">
        <Markdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
          {guideMarkdown}
        </Markdown>
      </div>
    </div>
  );
}
