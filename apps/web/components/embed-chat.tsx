"use client";

import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, AlertTriangle, ExternalLink, Info, Loader2, SendHorizontal, X } from "lucide-react";

import { SourceCard } from "@/components/source-card";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import {
  clearStoredVisitorToken,
  getStoredVisitorToken,
  loadTurnstileScript,
  setStoredVisitorToken,
} from "@/lib/turnstile";
import { cn } from "@/lib/utils";
import {
  type AssistantConfig,
  countChars,
  formatTemplate,
  formatUsage,
  type MessageResponse,
  resolveWidgetLocale,
  safeHref,
  WIDGET_STRINGS,
} from "@/lib/widget-strings";

type EmbedChatProps = {
  assistantKey: string;
  turnstileSiteKey: string;
  questionMaxChars: number;
};

type Turn =
  | { id: number; question: string; status: "pending" }
  | { id: number; question: string; status: "done"; response: MessageResponse }
  | { id: number; question: string; status: "error" };

type PendingTurnstile = {
  resolve: (token: string) => void;
  reject: (error: Error) => void;
};

function isAssistantConfig(value: unknown): value is AssistantConfig {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.name === "string" &&
    typeof obj.locale === "string" &&
    Array.isArray(obj.suggested_questions) &&
    obj.suggested_questions.every((item) => typeof item === "string")
  );
}

function isMessageResponse(value: unknown): value is MessageResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.conversation_id === "string" &&
    typeof obj.outcome === "string" &&
    Array.isArray(obj.statements) &&
    Array.isArray(obj.sources) &&
    Array.isArray(obj.related) &&
    typeof obj.usage === "object" &&
    obj.usage !== null
  );
}

export function EmbedChat({
  assistantKey,
  turnstileSiteKey,
  questionMaxChars,
}: EmbedChatProps) {
  const [config, setConfig] = useState<AssistantConfig | null>(null);
  const [initState, setInitState] = useState<"loading" | "ready" | "error">("loading");
  const [turnstileVisible, setTurnstileVisible] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [limitReached, setLimitReached] = useState(false);
  const [highlightedCardId, setHighlightedCardId] = useState<string | null>(null);

  const tokenRef = useRef<string | null>(null);
  const conversationIdRef = useRef<string | null>(null);
  const turnIdRef = useRef(0);
  const widgetIdRef = useRef<string | null>(null);
  const pendingTurnstileRef = useRef<PendingTurnstile | null>(null);
  const turnstileContainerRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bootstrapRef = useRef<{ key: string; promise: Promise<AssistantConfig> } | null>(null);

  const locale = resolveWidgetLocale(config?.locale);
  const strings = WIDGET_STRINGS[locale];
  const isPending = turns.some((turn) => turn.status === "pending");
  const charCount = countChars(input);
  const overLimit = charCount > questionMaxChars;
  const canSend =
    initState === "ready" &&
    config !== null &&
    !isPending &&
    !limitReached &&
    input.trim().length > 0 &&
    !overLimit;

  const postClose = useCallback(() => {
    window.parent.postMessage({ type: "crosscheck:close" }, "*");
  }, []);

  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        postClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [postClose]);

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current) {
        clearTimeout(highlightTimerRef.current);
      }
    };
  }, []);

  // Focus the question input once the panel finishes loading.
  useEffect(() => {
    if (initState === "ready" && !limitReached) {
      inputRef.current?.focus();
    }
  }, [initState, limitReached]);

  const requestTurnstileToken = useCallback(async (): Promise<string> => {
    setTurnstileVisible(true);
    try {
      const api = await loadTurnstileScript();
      const container = turnstileContainerRef.current;
      if (!container) {
        throw new Error("Turnstile container is not mounted");
      }

      return await new Promise<string>((resolve, reject) => {
        pendingTurnstileRef.current = { resolve, reject };

        const handleToken = (token: string) => {
          const pending = pendingTurnstileRef.current;
          pendingTurnstileRef.current = null;
          pending?.resolve(token);
        };
        const handleFailure = (message: string) => {
          const pending = pendingTurnstileRef.current;
          pendingTurnstileRef.current = null;
          pending?.reject(new Error(message));
        };

        if (widgetIdRef.current !== null && typeof api.reset === "function") {
          try {
            api.reset(widgetIdRef.current);
            return;
          } catch {
            widgetIdRef.current = null;
          }
        }

        container.replaceChildren();
        widgetIdRef.current = api.render(container, {
          sitekey: turnstileSiteKey,
          callback: handleToken,
          "error-callback": () => handleFailure("Turnstile challenge failed"),
          "timeout-callback": () => handleFailure("Turnstile challenge timed out"),
          "expired-callback": () => handleFailure("Turnstile challenge expired"),
        });
      });
    } finally {
      setTurnstileVisible(false);
    }
  }, [turnstileSiteKey]);

  const acquireFreshVisitorToken = useCallback(async (): Promise<string> => {
    clearStoredVisitorToken();
    tokenRef.current = null;
    // Replacing the visitor token starts a new visitor; drop any previous conversation id.
    conversationIdRef.current = null;

    const turnstileToken = await requestTurnstileToken();
    const response = await fetch("/v1/visitors", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ turnstile_token: turnstileToken }),
    });
    if (!response.ok) {
      throw new Error(`Visitor token request failed (${response.status})`);
    }
    const payload: unknown = await response.json();
    if (
      typeof payload !== "object" ||
      payload === null ||
      typeof (payload as Record<string, unknown>).visitor_token !== "string" ||
      !(payload as Record<string, unknown>).visitor_token
    ) {
      throw new Error("Visitor token response was invalid");
    }
    const visitorToken = (payload as { visitor_token: string }).visitor_token;
    tokenRef.current = visitorToken;
    setStoredVisitorToken(visitorToken);
    return visitorToken;
  }, [requestTurnstileToken]);

  const ensureVisitorToken = useCallback(async (): Promise<string> => {
    if (tokenRef.current) {
      return tokenRef.current;
    }
    const stored = getStoredVisitorToken();
    if (stored) {
      tokenRef.current = stored;
      return stored;
    }
    return acquireFreshVisitorToken();
  }, [acquireFreshVisitorToken]);

  const loadConfig = useCallback(async (): Promise<AssistantConfig> => {
    const url = `/v1/assistants/${encodeURIComponent(assistantKey)}`;
    let token = await ensureVisitorToken();

    let response = await fetch(url, {
      headers: { Authorization: `Bearer ${token}` },
    });

    if (response.status === 401) {
      token = await acquireFreshVisitorToken();
      response = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
      });
    }

    if (!response.ok) {
      if (response.status === 401) {
        clearStoredVisitorToken();
        tokenRef.current = null;
      }
      throw new Error(`Assistant config request failed (${response.status})`);
    }

    const payload: unknown = await response.json();
    if (!isAssistantConfig(payload)) {
      throw new Error("Assistant config response was invalid");
    }
    return payload;
  }, [acquireFreshVisitorToken, assistantKey, ensureVisitorToken]);

  useEffect(() => {
    let active = true;

    // Deduplicate across React StrictMode dev double-effect mounts for the same key.
    if (!bootstrapRef.current || bootstrapRef.current.key !== assistantKey) {
      bootstrapRef.current = { key: assistantKey, promise: loadConfig() };
    }
    const current = bootstrapRef.current;

    current.promise
      .then((loaded) => {
        if (!active) return;
        setConfig(loaded);
        setInitState("ready");
      })
      .catch(() => {
        if (!active) return;
        setInitState("error");
      });

    return () => {
      active = false;
    };
  }, [assistantKey, loadConfig]);

  const retryInit = useCallback(() => {
    setInitState("loading");
    const promise = loadConfig();
    bootstrapRef.current = { key: assistantKey, promise };
    promise
      .then((loaded) => {
        setConfig(loaded);
        setInitState("ready");
      })
      .catch(() => {
        setInitState("error");
      });
  }, [assistantKey, loadConfig]);

  const scrollToBottom = useCallback(() => {
    const el = scrollContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, []);

  const submitQuestion = useCallback(
    async (rawQuestion: string, replaceTurnId?: number) => {
      if (initState !== "ready" || !config || isPending || limitReached) {
        return;
      }
      if (rawQuestion.trim().length === 0 || countChars(rawQuestion) > questionMaxChars) {
        return;
      }

      const turnId = replaceTurnId ?? ++turnIdRef.current;
      setInput("");
      setTurns((prev) =>
        replaceTurnId !== undefined
          ? prev.map((t) =>
              t.id === replaceTurnId
                ? { id: turnId, question: rawQuestion, status: "pending" }
                : t,
            )
          : [...prev, { id: turnId, question: rawQuestion, status: "pending" }],
      );
      queueMicrotask(scrollToBottom);

      const url = `/v1/assistants/${encodeURIComponent(assistantKey)}/messages`;

      const postMessage = (token: string, conversationId: string | null) => {
        const body: { question: string; conversation_id?: string } = { question: rawQuestion };
        if (conversationId) {
          body.conversation_id = conversationId;
        }
        return fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify(body),
        });
      };

      const failTurn = () => {
        setTurns((prev) =>
          prev.map((t) =>
            t.id === turnId ? { id: turnId, question: rawQuestion, status: "error" } : t,
          ),
        );
        setInput(rawQuestion);
        queueMicrotask(scrollToBottom);
      };

      try {
        let token = await ensureVisitorToken();
        let response = await postMessage(token, conversationIdRef.current);

        if (response.status === 401) {
          token = await acquireFreshVisitorToken();
          // acquireFreshVisitorToken cleared conversationIdRef so retry starts a new conversation.
          response = await postMessage(token, null);
        }

        if (!response.ok) {
          if (response.status === 401) {
            clearStoredVisitorToken();
            tokenRef.current = null;
          }
          failTurn();
          return;
        }

        const payload: unknown = await response.json();
        if (!isMessageResponse(payload)) {
          failTurn();
          return;
        }

        // Every 200 response sets the conversation id, including outcome: "error".
        if (payload.conversation_id) {
          conversationIdRef.current = payload.conversation_id;
        }

        if (payload.outcome === "error") {
          failTurn();
          return;
        }

        if (payload.outcome === "limit_reached") {
          setLimitReached(true);
        }

        setTurns((prev) =>
          prev.map((t) =>
            t.id === turnId
              ? { id: turnId, question: rawQuestion, status: "done", response: payload }
              : t,
          ),
        );
        queueMicrotask(scrollToBottom);
      } catch {
        failTurn();
      }
    },
    [
      acquireFreshVisitorToken,
      assistantKey,
      config,
      ensureVisitorToken,
      initState,
      isPending,
      limitReached,
      questionMaxChars,
      scrollToBottom,
    ],
  );

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (canSend) {
      void submitQuestion(input);
    }
  };

  const handleTextareaKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) {
        void submitQuestion(input);
      }
    }
  };

  const jumpToSource = useCallback((cardId: string) => {
    const target = document.getElementById(cardId);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    setHighlightedCardId(cardId);
    if (highlightTimerRef.current) {
      clearTimeout(highlightTimerRef.current);
    }
    highlightTimerRef.current = setTimeout(() => {
      setHighlightedCardId((current) => (current === cardId ? null : current));
    }, 2000);
  }, []);

  const headerTitle = config
    ? formatTemplate(strings.title, { name: config.name })
    : "Crosscheck";

  return (
    <div
      data-testid="panel"
      lang={locale === "pt" ? "pt-BR" : "en"}
      className="fixed inset-0 flex flex-col overflow-hidden bg-background text-foreground"
    >
      <header className="flex shrink-0 items-start justify-between gap-3 border-b border-border bg-card px-4 py-3">
        <div className="min-w-0 flex-1">
          <h1 className="m-0 text-sm font-semibold leading-snug text-foreground [overflow-wrap:anywhere]">
            {headerTitle}
          </h1>
          {config ? (
            <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere]">
              {strings.intro}
            </p>
          ) : null}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={postClose}
          aria-label={strings.close}
          className="shrink-0 text-muted-foreground hover:text-foreground"
        >
          <X className="size-4" aria-hidden="true" />
        </Button>
      </header>

      <div
        ref={scrollContainerRef}
        className="min-h-0 flex-1 overflow-y-auto px-4 py-4"
      >
        <div className="mx-auto flex w-full max-w-[68ch] flex-col gap-5">
          {initState === "error" ? (
            <div className="space-y-3 rounded-lg border border-[var(--state-error-border)] bg-[var(--state-error-bg)] px-3.5 py-3 text-sm text-[var(--state-error)]">
              <div className="flex items-start gap-2">
                <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <span className="leading-relaxed">{strings.error}</span>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={retryInit}
                className="border-border bg-card text-foreground hover:bg-muted"
              >
                {strings.retry}
              </Button>
            </div>
          ) : null}

          {initState === "ready" &&
          config !== null &&
          turns.length === 0 &&
          !turnstileVisible &&
          config.suggested_questions.length > 0 ? (
            <section aria-label={strings.suggestions} className="space-y-2.5">
              <p className="text-xs font-medium text-muted-foreground">
                {strings.suggestions}
              </p>
              <div className="flex flex-col gap-2">
                {config.suggested_questions.map((question, index) => (
                  <Button
                    key={`${index}-${question}`}
                    type="button"
                    variant="outline"
                    onClick={() => void submitQuestion(question)}
                    disabled={isPending || limitReached}
                    className="h-auto w-full justify-start whitespace-normal border-border bg-card px-3 py-2 text-left text-sm font-normal leading-snug text-foreground hover:bg-muted [overflow-wrap:anywhere]"
                  >
                    {question}
                  </Button>
                ))}
              </div>
            </section>
          ) : null}

          {turns.map((turn) => (
            <article key={turn.id} className="min-w-0 space-y-3">
              <p className="text-sm leading-relaxed text-foreground [overflow-wrap:anywhere]">
                <span className="font-semibold text-muted-foreground">{strings.you}: </span>
                <span className="font-medium">{turn.question}</span>
              </p>

              {turn.status === "pending" ? (
                <div
                  data-testid="working"
                  role="status"
                  aria-live="polite"
                  className="rounded-lg border border-border bg-card px-3.5 py-3 text-sm text-foreground"
                >
                  <div className="flex items-center gap-2 font-medium">
                    <Loader2
                      className="size-4 shrink-0 animate-spin text-primary"
                      aria-hidden="true"
                    />
                    <span>{strings.working}</span>
                  </div>
                  <ul className="mt-2 space-y-1 pl-6 text-xs text-muted-foreground">
                    <li className="list-disc">{strings.stepSearch}</li>
                    <li className="list-disc">{strings.stepCheck}</li>
                  </ul>
                </div>
              ) : null}

              {turn.status === "error" ? (
                <div className="space-y-3 rounded-lg border border-[var(--state-error-border)] bg-[var(--state-error-bg)] px-3.5 py-3 text-sm text-[var(--state-error)]">
                  <div className="flex items-start gap-2">
                    <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <span className="leading-relaxed">{strings.error}</span>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={isPending || limitReached}
                    onClick={() => void submitQuestion(turn.question, turn.id)}
                    className="border-border bg-card text-foreground hover:bg-muted"
                  >
                    {strings.retry}
                  </Button>
                </div>
              ) : null}

              {turn.status === "done" &&
              (turn.response.outcome === "answered" ||
                turn.response.outcome === "partially_verified") ? (
                <div className="min-w-0 space-y-3">
                  {turn.response.outcome === "partially_verified" ? (
                    <div className="flex items-start gap-2 rounded-lg border border-[var(--state-partial-border)] bg-[var(--state-partial-bg)] px-3 py-2 text-xs leading-relaxed text-[var(--state-partial)]">
                      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      <span>{strings.partial}</span>
                    </div>
                  ) : null}

                  <div className="min-w-0 space-y-2 text-sm leading-relaxed text-foreground">
                    {turn.response.statements.map((statement, index) => (
                      <p key={index} className="min-w-0 [overflow-wrap:anywhere]">
                        <span>{statement.text}</span>
                        {statement.sources.length > 0 ? (
                          <span className="ml-1 inline-flex flex-wrap gap-1 align-baseline font-mono text-xs">
                            {statement.sources.map((sourceNumber, srcIndex) => {
                              const cardId = `turn-${turn.id}-source-${sourceNumber}`;
                              return (
                                <a
                                  key={`${srcIndex}-${sourceNumber}`}
                                  href={`#${cardId}`}
                                  onClick={(event) => {
                                    event.preventDefault();
                                    jumpToSource(cardId);
                                  }}
                                  className="rounded-sm font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                >
                                  [{sourceNumber}]
                                </a>
                              );
                            })}
                          </span>
                        ) : null}
                      </p>
                    ))}
                  </div>

                  {turn.response.sources.length > 0 ? (
                    <section className="space-y-2 pt-1">
                      <h2 className="text-xs font-semibold tracking-wide text-muted-foreground">
                        {strings.sources}
                      </h2>
                      <div className="space-y-2">
                        {turn.response.sources.map((source) => {
                          const cardId = `turn-${turn.id}-source-${source.n}`;
                          return (
                            <SourceCard
                              key={cardId}
                              id={cardId}
                              source={source}
                              strings={strings}
                              highlighted={highlightedCardId === cardId}
                            />
                          );
                        })}
                      </div>
                    </section>
                  ) : null}

                  <p className="font-mono text-xs text-muted-foreground">
                    {formatUsage(turn.response.usage, locale)}
                  </p>
                </div>
              ) : null}

              {turn.status === "done" &&
              (turn.response.outcome === "refused_no_evidence" ||
                turn.response.outcome === "refused_unverified") ? (
                <div className="min-w-0 space-y-3">
                  <div className="flex items-start gap-2 rounded-lg border border-border bg-muted/60 px-3.5 py-2.5 text-sm leading-relaxed text-foreground">
                    <Info
                      className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <span className="[overflow-wrap:anywhere]">
                      {formatTemplate(strings.refused, { name: config?.name ?? "" })}
                    </span>
                  </div>

                  {turn.response.related.length > 0 ? (
                    <div className="min-w-0 space-y-1.5">
                      <p className="text-xs font-medium text-muted-foreground">
                        {strings.related}
                      </p>
                      <ul className="space-y-1.5">
                        {turn.response.related.map((item, index) => {
                          const href = safeHref(item.url);
                          const label = `${item.title} · ${formatTemplate(strings.sourcePage, { page: item.page })}`;
                          return (
                            <li key={`${index}-${item.url}`} className="min-w-0 text-xs">
                              {href ? (
                                <a
                                  href={href}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-baseline gap-1 text-primary underline-offset-4 hover:underline focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [overflow-wrap:anywhere]"
                                >
                                  <span>{label}</span>
                                  <ExternalLink
                                    className="size-3 shrink-0 self-center"
                                    aria-hidden="true"
                                  />
                                </a>
                              ) : (
                                <span className="text-muted-foreground [overflow-wrap:anywhere]">
                                  {label}
                                </span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  ) : null}

                  <p className="font-mono text-xs text-muted-foreground">
                    {formatUsage(turn.response.usage, locale)}
                  </p>
                </div>
              ) : null}

              {turn.status === "done" && turn.response.outcome === "limit_reached" ? (
                <div className="space-y-3 rounded-lg border border-border bg-muted/60 px-3.5 py-3 text-sm text-foreground">
                  <div className="flex items-start gap-2">
                    <Info
                      className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <span className="leading-relaxed">{strings.limit}</span>
                  </div>
                  <Button
                    asChild
                    variant="outline"
                    size="sm"
                    className="border-border bg-card text-foreground hover:bg-muted"
                  >
                    <a href="/" target="_blank" rel="noopener noreferrer">
                      <span>{strings.limitHome}</span>
                      <ExternalLink className="size-3.5" aria-hidden="true" />
                    </a>
                  </Button>
                </div>
              ) : null}
            </article>
          ))}

          <div
            className={cn(
              turnstileVisible
                ? "flex min-h-16 items-center justify-center py-2"
                : "sr-only",
            )}
            aria-hidden={!turnstileVisible}
          >
            <div ref={turnstileContainerRef} />
          </div>
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        className="shrink-0 border-t border-border bg-card px-3 py-2.5"
      >
        <div className="mx-auto w-full max-w-[68ch] space-y-1.5">
          <div className="flex items-end gap-2">
            <Textarea
              ref={inputRef}
              rows={1}
              value={input}
              disabled={limitReached || initState !== "ready"}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleTextareaKeyDown}
              placeholder={limitReached ? strings.limitPaused : strings.placeholder}
              aria-invalid={overLimit || undefined}
              className="max-h-28 min-h-9 min-w-0 flex-1 resize-none border-input bg-background px-3 py-2 text-sm leading-snug"
            />
            <Button
              type="submit"
              disabled={!canSend}
              size="default"
              className="h-9 shrink-0 px-3"
            >
              <span>{strings.send}</span>
              <SendHorizontal className="size-3.5" aria-hidden="true" />
            </Button>
          </div>
          <div className="flex justify-end">
            <span
              className={cn(
                "font-mono text-xs",
                overLimit ? "font-medium text-destructive" : "text-muted-foreground",
              )}
            >
              {formatTemplate(strings.counter, { n: charCount, max: questionMaxChars })}
            </span>
          </div>
        </div>
      </form>
    </div>
  );
}
