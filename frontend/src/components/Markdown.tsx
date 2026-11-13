import { forwardRef, useMemo } from "react";
import type { Element, ElementContent, Root } from "hast";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeRaw from "rehype-raw";
import rehypeSanitize from "rehype-sanitize";
import { cn } from "../lib/utils";

export interface KeywordHighlights {
  primary: string[];
  secondary: string[];
}

type Kind = "primary" | "secondary";

const MARK_CLASS: Record<Kind, string[]> = {
  primary: ["rounded-sm", "bg-emerald-300/60", "px-0.5", "text-inherit", "dark:bg-emerald-400/35"],
  secondary: ["rounded-sm", "bg-yellow-300/70", "px-0.5", "text-inherit", "dark:bg-yellow-400/30"],
};

// Text inside these is code or existing highlights, not prose, so it is left alone.
const SKIP_TAGS = new Set(["code", "pre", "script", "style", "mark"]);

// The backslash is built from its character code so the regex pieces below stay readable.
const BACKSLASH = String.fromCharCode(92);
const REGEX_SPECIALS = new Set(Array.from(".*+?^${}()|[]" + BACKSLASH));
const escapeRegExp = (s: string) => Array.from(s, (c) => (REGEX_SPECIALS.has(c) ? BACKSLASH + c : c)).join("");
// A letter or digit in any language. Used to match whole words only.
const WORD_CHAR = `[${BACKSLASH}p{L}${BACKSLASH}p{N}]`;

/**
 * A rehype plugin that wraps every occurrence of the given keywords in <mark data-kw="primary|secondary">.
 * It runs on the rendered tree, so it also finds keywords in headings, lists and bold text, and it never
 * changes the stored article. Matches are case-insensitive and whole-word.
 */
function rehypeHighlightKeywords({ primary, secondary }: KeywordHighlights) {
  const kinds = new Map<string, Kind>();
  // Secondary first so a keyword that is also primary ends up as primary.
  secondary.forEach((k) => k.trim() && kinds.set(k.trim().toLowerCase(), "secondary"));
  primary.forEach((k) => k.trim() && kinds.set(k.trim().toLowerCase(), "primary"));

  return () => {
    if (kinds.size === 0) return () => {};

    // Longest first so "social media marketing plan" wins over "social media".
    const words = [...kinds.keys()].sort((a, b) => b.length - a.length);
    const pattern = new RegExp(`(?<!${WORD_CHAR})(${words.map(escapeRegExp).join("|")})(?!${WORD_CHAR})`, "giu");

    const split = (text: string): ElementContent[] | null => {
      const out: ElementContent[] = [];
      let last = 0;
      for (const m of text.matchAll(pattern)) {
        const kind = kinds.get(m[0].toLowerCase());
        if (!kind || m.index === undefined) continue;
        if (m.index > last) out.push({ type: "text", value: text.slice(last, m.index) });
        out.push({
          type: "element",
          tagName: "mark",
          properties: { className: MARK_CLASS[kind], dataKw: kind },
          children: [{ type: "text", value: m[0] }],
        });
        last = m.index + m[0].length;
      }
      if (out.length === 0) return null;
      if (last < text.length) out.push({ type: "text", value: text.slice(last) });
      return out;
    };

    const walk = (node: Root | Element) => {
      const next: ElementContent[] = [];
      for (const child of node.children as ElementContent[]) {
        if (child.type === "text") {
          next.push(...(split(child.value) ?? [child]));
        } else {
          if (child.type === "element" && !SKIP_TAGS.has(child.tagName)) walk(child);
          next.push(child);
        }
      }
      node.children = next as typeof node.children;
    };

    return (tree: Root) => walk(tree);
  };
}

/** Renders LLM output that may be Markdown, HTML, or a mix — sanitized. */
export const Markdown = forwardRef<
  HTMLDivElement,
  { children: string; className?: string; highlights?: KeywordHighlights }
>(function Markdown({ children, className, highlights }, ref) {
  // Stable string keys, so the plugin list is only rebuilt when the keywords really change.
  const primaryKey = JSON.stringify(highlights?.primary ?? []);
  const secondaryKey = JSON.stringify(highlights?.secondary ?? []);
  const rehypePlugins = useMemo(
    () => [
      rehypeRaw,
      rehypeSanitize,
      // After sanitizing, so the highlight markup isn't stripped.
      rehypeHighlightKeywords({
        primary: JSON.parse(primaryKey) as string[],
        secondary: JSON.parse(secondaryKey) as string[],
      }),
    ],
    [primaryKey, secondaryKey],
  );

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
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={rehypePlugins}>
        {children}
      </ReactMarkdown>
    </div>
  );
});
