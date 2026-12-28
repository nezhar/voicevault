import React from 'react';
import ReactMarkdown, { Components } from 'react-markdown';

// LLM output (chat answers, summaries): compact styles that fit a bubble or a panel.
// The text follows whatever was said or pasted into a transcript, so it must not make
// the browser contact another server by itself: an image address could carry the
// transcript along. Images show their description, links open only when clicked.
const components: Components = {
  img: ({ alt }) => <span className="italic text-gray-500">[Image{alt ? `: ${alt}` : ''}]</span>,
  a: ({ href, children }) => (
    <a
      href={href}
      title={href}
      target="_blank"
      rel="noopener noreferrer"
      className="underline hover:no-underline"
    >
      {children}
    </a>
  ),
  p: ({ children }) => <p className="mb-2 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="mb-2 list-inside list-disc space-y-1">{children}</ul>,
  ol: ({ children }) => <ol className="mb-2 list-inside list-decimal space-y-1">{children}</ol>,
  li: ({ children }) => <li className="mb-1">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
  em: ({ children }) => <em className="italic">{children}</em>,
  code: ({ children, className }) => {
    const content = String(children);
    const isBlockCode = Boolean(className) || content.includes('\n');
    if (!isBlockCode) {
      return (
        <code className="rounded bg-gray-200 px-1 py-0.5 font-mono text-xs text-gray-800">
          {children}
        </code>
      );
    }
    return (
      <pre className="my-2 overflow-x-auto rounded bg-gray-800 p-2 text-xs text-green-400">
        <code>{children}</code>
      </pre>
    );
  },
  blockquote: ({ children }) => (
    <blockquote className="my-2 border-l-4 border-gray-300 pl-4 italic">{children}</blockquote>
  ),
  h1: ({ children }) => <h1 className="mb-2 text-lg font-bold">{children}</h1>,
  h2: ({ children }) => <h2 className="mb-2 text-base font-bold">{children}</h2>,
  h3: ({ children }) => <h3 className="mb-2 text-sm font-bold">{children}</h3>,
};

export const Markdown: React.FC<{ children: string }> = ({ children }) => (
  <ReactMarkdown components={components}>{children}</ReactMarkdown>
);
