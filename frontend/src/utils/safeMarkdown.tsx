/**
 * Safe inline Markdown renderer for NLQ answer prose.
 * Supports ONLY **bold** and *italic* using pure React nodes (zero dangerouslySetInnerHTML).
 * Any raw HTML or script markup is rendered literally as escaped text.
 */

import type { ReactNode } from "react";

export type InlineMarkdownToken =
  | { readonly kind: "text"; readonly value: string }
  | { readonly kind: "bold"; readonly value: string }
  | { readonly kind: "italic"; readonly value: string };

/** Tokenize inline **bold** and *italic* spans without interpreting HTML or nested scripts. */
export function parseSafeInlineMarkdown(text: string): InlineMarkdownToken[] {
  if (!text) {
    return [];
  }

  const tokens: InlineMarkdownToken[] = [];
  let cursor = 0;
  let plainBuffer = "";

  const flushPlain = () => {
    if (plainBuffer) {
      tokens.push({ kind: "text", value: plainBuffer });
      plainBuffer = "";
    }
  };

  while (cursor < text.length) {
    // Check **bold** first so double asterisks aren't treated as empty italics.
    if (text.startsWith("**", cursor)) {
      const closeIdx = text.indexOf("**", cursor + 2);
      if (closeIdx > cursor + 2) {
        const inner = text.slice(cursor + 2, closeIdx);
        flushPlain();
        tokens.push({ kind: "bold", value: inner });
        cursor = closeIdx + 2;
        continue;
      }
      plainBuffer += "**";
      cursor += 2;
      continue;
    }

    if (text[cursor] === "*") {
      const closeIdx = text.indexOf("*", cursor + 1);
      if (closeIdx > cursor + 1) {
        const inner = text.slice(cursor + 1, closeIdx);
        flushPlain();
        tokens.push({ kind: "italic", value: inner });
        cursor = closeIdx + 1;
        continue;
      }
      plainBuffer += "*";
      cursor += 1;
      continue;
    }

    plainBuffer += text[cursor];
    cursor += 1;
  }

  flushPlain();
  return tokens;
}

export interface SafeMarkdownProps {
  readonly text: string;
  readonly className?: string;
}

export function SafeMarkdown({ text, className }: SafeMarkdownProps) {
  const tokens = parseSafeInlineMarkdown(text);

  const nodes: ReactNode[] = tokens.map((token, idx) => {
    if (token.kind === "bold") {
      return (
        <strong key={idx} className="font-semibold text-on-surface">
          {token.value}
        </strong>
      );
    }
    if (token.kind === "italic") {
      return (
        <em key={idx} className="italic text-secondary">
          {token.value}
        </em>
      );
    }
    return token.value;
  });

  return <p className={className}>{nodes}</p>;
}
