import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Button, Dialog } from "../ui";
import { TopicKeywordsField } from "./TopicKeywordsField";
import { WordCountField, parseWordCount } from "./WordCountField";

/**
 * The "Article configuration" popup (length and keywords) used before writing a
 * new article and before rewriting one. Its main button starts the job.
 */
export function ArticleConfigDialog({
  open,
  onClose,
  subtitle,
  websiteId,
  topicId,
  wordCount,
  onWordCountChange,
  actionLabel,
  actionIcon,
  onAction,
  notice,
}: {
  open: boolean;
  onClose: () => void;
  subtitle: string;
  websiteId: number;
  topicId: number;
  wordCount: string;
  onWordCountChange: (v: string) => void;
  actionLabel: string;
  actionIcon: LucideIcon;
  /** Called with the parsed target length (null = the writer's default). */
  onAction: (wordCount: number | null) => void;
  notice?: ReactNode;
}) {
  const { value, error } = parseWordCount(wordCount);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Article configuration"
      description={subtitle}
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={() => onWordCountChange("")}>
            Reset
          </Button>
          <Button icon={actionIcon} disabled={!!error} onClick={() => onAction(value)}>
            {actionLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        {notice}
        <WordCountField value={wordCount} onChange={onWordCountChange} error={error} />
        <TopicKeywordsField websiteId={websiteId} topicId={topicId} />
      </div>
    </Dialog>
  );
}
