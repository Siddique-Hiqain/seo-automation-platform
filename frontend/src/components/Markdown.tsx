import { forwardRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeRaw from "rehype-raw";
import rehypeSanitize from "rehype-sanitize";
import { cn } from "../lib/utils";

/** Renders LLM output that may be Markdown, HTML, or a mix — sanitized. */
export const Markdown = forwardRef<HTMLDivElement, { children: string; className?: string }>(function Markdown(
  { children, className },
  ref,
) {
  return (
    <div
      ref={ref}
      className={cn(
        "prose max-w-none dark:prose-invert prose-headings:scroll-mt-24 prose-headings:font-semibold prose-headings:tracking-tight prose-a:text-brand-600 dark:prose-a:text-brand-400 prose-img:rounded-xl",
        // Style agent-generated visuals. The editor strips inline styles, so tables
        // are styled here; the backend's inline styles carry the look to WordPress.
        "[&_figure]:my-6",
        "[&_table]:w-full [&_table]:border-collapse [&_table]:text-sm",
        "[&_thead]:bg-surface-2/70 [&_tbody_tr:nth-child(even)]:bg-surface-2/30",
        "[&_th]:border [&_th]:border-line [&_th]:px-3.5 [&_th]:py-2.5 [&_th]:text-left [&_th]:font-semibold [&_th]:text-ink",
        "[&_td]:border [&_td]:border-line [&_td]:px-3.5 [&_td]:py-2.5 [&_td]:text-ink-2",
        className,
      )}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeRaw, rehypeSanitize]}>
        {children}
      </ReactMarkdown>
    </div>
  );
});
