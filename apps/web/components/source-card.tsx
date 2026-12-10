"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import {
  formatTemplate,
  type MessageSource,
  safeHref,
  type WidgetStrings,
} from "@/lib/widget-strings";

type SourceCardProps = {
  id: string;
  source: MessageSource;
  strings: WidgetStrings;
  highlighted: boolean;
};

export function SourceCard({ id, source, strings, highlighted }: SourceCardProps) {
  const quoteRef = useRef<HTMLQuoteElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [isClamped, setIsClamped] = useState(false);

  useLayoutEffect(() => {
    const el = quoteRef.current;
    if (!el || expanded) {
      return;
    }

    const measure = () => {
      setIsClamped(el.scrollHeight > el.clientHeight + 1);
    };

    measure();
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [expanded, source.quote]);

  const pageLabel = formatTemplate(strings.sourcePage, { page: source.page });
  const revisionLabel =
    source.revision !== null && source.revision !== ""
      ? formatTemplate(strings.sourceRevision, { revision: source.revision })
      : null;
  const href = safeHref(source.url);

  return (
    <Card
      id={id}
      size="sm"
      data-testid="source-card"
      data-highlighted={highlighted ? "true" : undefined}
      className={cn(
        "gap-2 rounded-lg border border-border bg-card py-3 ring-0 transition-shadow",
        highlighted && "ring-2 ring-primary ring-offset-2 ring-offset-background",
      )}
    >
      <CardContent className="space-y-2 px-3">
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="inline-flex h-5 min-w-5 shrink-0 items-center justify-center rounded bg-muted px-1.5 font-mono text-xs font-semibold text-foreground">
            {source.n}
          </span>
          <div className="min-w-0 flex-1 text-xs leading-snug">
            <span className="font-medium text-foreground [overflow-wrap:anywhere]">
              {source.title}
            </span>
            <span className="text-muted-foreground"> · </span>
            <span className="font-mono text-muted-foreground">{pageLabel}</span>
          </div>
        </div>

        <div className="min-w-0">
          <blockquote
            ref={quoteRef}
            className={cn(
              "border-l-2 border-border pl-3 font-sans text-xs leading-relaxed text-foreground italic [overflow-wrap:anywhere]",
              !expanded && "line-clamp-3",
            )}
          >
            &ldquo;{source.quote}&rdquo;
          </blockquote>
          {isClamped && !expanded ? (
            <Button
              type="button"
              variant="link"
              size="xs"
              onClick={() => setExpanded(true)}
              className="mt-1 h-auto px-0 text-xs"
            >
              {strings.sourceMore}
            </Button>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-0.5 font-mono text-xs text-muted-foreground">
          {revisionLabel ? (
            <span className="min-w-0 [overflow-wrap:anywhere]">{revisionLabel}</span>
          ) : (
            <span aria-hidden="true" />
          )}
          {href ? (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex shrink-0 items-center gap-1 font-sans text-xs font-medium text-primary underline-offset-4 hover:underline focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span>{strings.sourceOpen}</span>
              <ExternalLink className="size-3" aria-hidden="true" />
            </a>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
