"use client";

import {
  type ChangeEvent,
  type DragEvent,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { AlertCircle, CheckCircle2, Clock, Loader2, Upload, XCircle } from "lucide-react";

import { EmbedChat } from "@/components/embed-chat";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { SITE_STRINGS, type SiteLang } from "@/lib/site-strings";
import type { TryRuntimeConfig } from "@/lib/try-config";
import {
  extractReasonCode,
  formatTryReason,
  hoursLeft,
  isSandboxCreateResponse,
  isSandboxStatus,
  type SandboxStatus,
} from "@/lib/try-helpers";
import { createVisitorToken, runTurnstileChallenge } from "@/lib/turnstile";
import { cn } from "@/lib/utils";
import { formatTemplate } from "@/lib/widget-strings";

// Status polling cadence while any stored file is pending or processing (D-038 point 4).
export const TRY_POLL_MS = 2000;

const BYTES_PER_MIB = 1024 * 1024;

type TryPageProps = {
  lang: SiteLang;
  turnstileSiteKey: string;
  questionMaxChars: number;
  limits: TryRuntimeConfig;
};

type TrialSession = {
  key: string;
  expiresAt: string;
  token: string;
};

type LocalFileRow =
  | { localId: number; name: string; state: "waiting" }
  | { localId: number; name: string; state: "reading" }
  | { localId: number; name: string; state: "rejected"; reasonCode: string | null };

type QueuedUpload = {
  localId: number;
  file: File;
};

export function TryPage({
  lang,
  turnstileSiteKey,
  questionMaxChars,
  limits,
}: TryPageProps) {
  const strings = SITE_STRINGS[lang];
  const acceptId = useId();
  const fileInputId = useId();
  const pagesLabelId = useId();

  const [accepted, setAccepted] = useState(false);
  const [starting, setStarting] = useState(false);
  const [turnstileVisible, setTurnstileVisible] = useState(false);
  const [noticeBanner, setNoticeBanner] = useState<"error" | "lost" | null>(null);
  const [trial, setTrial] = useState<TrialSession | null>(null);
  const [sandboxStatus, setSandboxStatus] = useState<SandboxStatus | null>(null);
  const [statusTick, setStatusTick] = useState(0);
  const [localRows, setLocalRows] = useState<LocalFileRow[]>([]);
  const [isDragging, setIsDragging] = useState(false);

  const mountedRef = useRef(true);
  const startingRef = useRef(false);
  const sessionIdRef = useRef(0);
  const statusSeqRef = useRef(0);
  const latestStatusSeqRef = useRef(0);
  const localRowIdRef = useRef(0);
  const uploadQueueRef = useRef<QueuedUpload[]>([]);
  const uploadingRef = useRef(false);
  const turnstileContainerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const handleLostTrial = useCallback((sessionId: number) => {
    if (!mountedRef.current || sessionIdRef.current !== sessionId) {
      return;
    }
    sessionIdRef.current += 1;
    uploadQueueRef.current = [];
    setTrial(null);
    setSandboxStatus(null);
    setLocalRows([]);
    setAccepted(false);
    setIsDragging(false);
    setNoticeBanner("lost");
  }, []);

  const loadStatus = useCallback(
    async (
      activeTrial: TrialSession,
      sessionId: number,
      onApplied?: () => void,
    ): Promise<"ok" | "lost" | "error"> => {
      const seq = ++statusSeqRef.current;
      try {
        const response = await fetch(
          `/v1/sandboxes/${encodeURIComponent(activeTrial.key)}`,
          {
            headers: { Authorization: `Bearer ${activeTrial.token}` },
          },
        );
        if (!mountedRef.current || sessionIdRef.current !== sessionId) {
          return "lost";
        }
        if (response.status === 401 || response.status === 404) {
          handleLostTrial(sessionId);
          return "lost";
        }
        if (!response.ok) {
          setStatusTick((tick) => tick + 1);
          return "error";
        }
        const payload: unknown = await response.json();
        if (!mountedRef.current || sessionIdRef.current !== sessionId) {
          return "lost";
        }
        if (!isSandboxStatus(payload)) {
          setStatusTick((tick) => tick + 1);
          return "error";
        }
        if (seq >= latestStatusSeqRef.current) {
          latestStatusSeqRef.current = seq;
          setSandboxStatus(payload);
          setStatusTick((tick) => tick + 1);
        }
        onApplied?.();
        return "ok";
      } catch {
        if (mountedRef.current && sessionIdRef.current === sessionId) {
          setStatusTick((tick) => tick + 1);
        }
        return "error";
      }
    },
    [handleLostTrial],
  );

  const hasActiveStoredFile =
    sandboxStatus !== null &&
    sandboxStatus.files.some(
      (file) => file.status === "pending" || file.status === "processing",
    );

  const hasReadyFile =
    sandboxStatus !== null && sandboxStatus.files.some((file) => file.status === "ready");

  useEffect(() => {
    if (!trial || !hasActiveStoredFile) {
      return;
    }
    const sessionId = sessionIdRef.current;
    const timer = setTimeout(() => {
      void loadStatus(trial, sessionId);
    }, TRY_POLL_MS);
    return () => clearTimeout(timer);
  }, [trial, hasActiveStoredFile, statusTick, loadStatus]);

  const handleStart = useCallback(async () => {
    if (!accepted || startingRef.current) {
      return;
    }
    startingRef.current = true;
    setStarting(true);
    setNoticeBanner(null);

    try {
      const container = turnstileContainerRef.current;
      if (!container) {
        throw new Error("Turnstile container is not mounted");
      }

      let turnstileToken: string;
      setTurnstileVisible(true);
      try {
        turnstileToken = await runTurnstileChallenge(container, turnstileSiteKey);
      } finally {
        if (mountedRef.current) {
          setTurnstileVisible(false);
        }
      }

      if (!mountedRef.current) {
        return;
      }

      const visitorToken = await createVisitorToken(turnstileToken);
      if (!mountedRef.current) {
        return;
      }

      const response = await fetch("/v1/sandboxes", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${visitorToken}`,
        },
        body: JSON.stringify({ accept_notice: true, locale: lang }),
      });

      if (!mountedRef.current) {
        return;
      }

      if (response.status !== 201) {
        throw new Error(`Sandbox create failed (${response.status})`);
      }

      const payload: unknown = await response.json();
      if (!mountedRef.current) {
        return;
      }
      if (!isSandboxCreateResponse(payload)) {
        throw new Error("Sandbox create response was invalid");
      }

      const nextSessionId = sessionIdRef.current + 1;
      sessionIdRef.current = nextSessionId;
      statusSeqRef.current = 0;
      latestStatusSeqRef.current = 0;
      uploadQueueRef.current = [];

      const nextTrial: TrialSession = {
        key: payload.key,
        expiresAt: payload.expires_at,
        token: visitorToken,
      };
      setTrial(nextTrial);
      setSandboxStatus(null);
      setLocalRows([]);
      setNoticeBanner(null);

      void loadStatus(nextTrial, nextSessionId);
    } catch {
      if (mountedRef.current) {
        setNoticeBanner("error");
      }
    } finally {
      startingRef.current = false;
      if (mountedRef.current) {
        setStarting(false);
      }
    }
  }, [accepted, lang, loadStatus, turnstileSiteKey]);

  const drainUploadQueue = useCallback(
    async (activeTrial: TrialSession, sessionId: number) => {
      if (uploadingRef.current) {
        return;
      }
      uploadingRef.current = true;

      try {
        while (uploadQueueRef.current.length > 0) {
          if (!mountedRef.current || sessionIdRef.current !== sessionId) {
            return;
          }
          const next = uploadQueueRef.current.shift();
          if (!next) {
            break;
          }

          setLocalRows((prev) =>
            prev.map((row) =>
              row.localId === next.localId
                ? { localId: row.localId, name: row.name, state: "reading" }
                : row,
            ),
          );

          const formData = new FormData();
          formData.append("file", next.file, next.file.name);

          let response: Response;
          try {
            response = await fetch(
              `/v1/sandboxes/${encodeURIComponent(activeTrial.key)}/documents`,
              {
                method: "POST",
                headers: { Authorization: `Bearer ${activeTrial.token}` },
                body: formData,
              },
            );
          } catch {
            if (!mountedRef.current || sessionIdRef.current !== sessionId) {
              return;
            }
            setLocalRows((prev) =>
              prev.map((row) =>
                row.localId === next.localId
                  ? { localId: row.localId, name: row.name, state: "rejected", reasonCode: null }
                  : row,
              ),
            );
            continue;
          }

          if (!mountedRef.current || sessionIdRef.current !== sessionId) {
            return;
          }

          if (response.status === 401 || response.status === 404) {
            handleLostTrial(sessionId);
            return;
          }

          if (response.status === 201) {
            let removed = false;
            const outcome = await loadStatus(activeTrial, sessionId, () => {
              removed = true;
              setLocalRows((prev) => prev.filter((row) => row.localId !== next.localId));
            });
            if (!mountedRef.current || sessionIdRef.current !== sessionId || outcome === "lost") {
              return;
            }
            if (!removed) {
              setLocalRows((prev) => prev.filter((row) => row.localId !== next.localId));
            }
            continue;
          }

          let reasonCode: string | null = null;
          try {
            const payload: unknown = await response.json();
            reasonCode = extractReasonCode(payload);
          } catch {
            reasonCode = null;
          }

          if (!mountedRef.current || sessionIdRef.current !== sessionId) {
            return;
          }

          setLocalRows((prev) =>
            prev.map((row) =>
              row.localId === next.localId
                ? { localId: row.localId, name: row.name, state: "rejected", reasonCode }
                : row,
            ),
          );
        }
      } finally {
        uploadingRef.current = false;
        if (
          mountedRef.current &&
          sessionIdRef.current === sessionId &&
          uploadQueueRef.current.length > 0
        ) {
          void drainUploadQueue(activeTrial, sessionId);
        }
      }
    },
    [handleLostTrial, loadStatus],
  );

  const enqueueFiles = useCallback(
    (fileList: FileList | File[] | null) => {
      if (!trial || !fileList || fileList.length === 0) {
        return;
      }
      const picked = Array.from(fileList);
      const maxBytes = limits.maxFileMb * BYTES_PER_MIB;
      const addedRows: LocalFileRow[] = [];
      let enqueuedAny = false;

      for (const file of picked) {
        const localId = ++localRowIdRef.current;
        if (file.size > maxBytes) {
          addedRows.push({
            localId,
            name: file.name,
            state: "rejected",
            reasonCode: "file_too_large",
          });
        } else {
          addedRows.push({
            localId,
            name: file.name,
            state: "waiting",
          });
          uploadQueueRef.current.push({ localId, file });
          enqueuedAny = true;
        }
      }

      setLocalRows((prev) => [...prev, ...addedRows]);
      if (enqueuedAny && !uploadingRef.current) {
        void drainUploadQueue(trial, sessionIdRef.current);
      }
    },
    [drainUploadQueue, limits.maxFileMb, trial],
  );

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    enqueueFiles(event.target.files);
    // Reset so selecting the same file again triggers onChange.
    event.target.value = "";
  };

  const handleDragOver = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (event: DragEvent<HTMLLabelElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
      setIsDragging(false);
    }
  };

  const handleDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setIsDragging(false);
    enqueueFiles(event.dataTransfer.files);
  };

  const storedFiles = sandboxStatus?.files ?? [];
  const hasAnyFileRow = storedFiles.length > 0 || localRows.length > 0;
  const pagesUsed = sandboxStatus?.budget.pages.used ?? 0;
  const pagesMax = sandboxStatus?.budget.pages.max ?? 0;
  const progressPercent =
    pagesMax > 0 ? Math.min(100, Math.max(0, (pagesUsed / pagesMax) * 100)) : 0;

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader className="gap-2">
          <h1 className="font-heading text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
            {strings["try.title"]}
          </h1>
          <p className="text-sm leading-relaxed text-muted-foreground">
            {formatTemplate(strings["try.notice"], { hours: limits.ttlHours })}
          </p>
        </CardHeader>

        {trial === null ? (
          <CardContent className="space-y-4">
            {noticeBanner !== null ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-[var(--state-error-border)] bg-[var(--state-error-bg)] px-3.5 py-2.5 text-sm leading-relaxed text-[var(--state-error)]"
              >
                <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <span>
                  {noticeBanner === "lost" ? strings["try.lost"] : strings["try.error"]}
                </span>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-4">
              <label
                htmlFor={acceptId}
                className="inline-flex cursor-pointer items-center gap-2.5 text-sm font-medium text-foreground select-none"
              >
                <input
                  id={acceptId}
                  type="checkbox"
                  checked={accepted}
                  disabled={starting}
                  onChange={(event) => setAccepted(event.target.checked)}
                  className="size-4 rounded border-input accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card"
                />
                <span>{strings["try.accept"]}</span>
              </label>

              <Button
                type="button"
                size="lg"
                disabled={!accepted || starting}
                onClick={() => void handleStart()}
              >
                {starting ? (
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                ) : null}
                <span>{strings["try.start"]}</span>
              </Button>
            </div>

            <div
              className={cn(
                turnstileVisible ? "flex min-h-16 items-center py-1" : "sr-only",
              )}
              aria-hidden={!turnstileVisible}
            >
              <div ref={turnstileContainerRef} />
            </div>
          </CardContent>
        ) : null}
      </Card>

      {trial !== null ? (
        <div
          className={cn(
            "grid grid-cols-1 gap-6",
            hasReadyFile && "lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:items-start",
          )}
        >
          <div className="flex min-w-0 flex-col gap-6">
            <Card>
              <CardContent className="space-y-3">
                <label
                  htmlFor={fileInputId}
                  onDragOver={handleDragOver}
                  onDragLeave={handleDragLeave}
                  onDrop={handleDrop}
                  className={cn(
                    "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-card",
                    isDragging
                      ? "border-primary bg-accent/50 text-foreground"
                      : "border-border bg-background/60 text-foreground hover:border-primary/60 hover:bg-accent/30",
                  )}
                >
                  <Upload className="size-5 text-muted-foreground" aria-hidden="true" />
                  <span className="text-sm font-medium">{strings["try.drop"]}</span>
                  <input
                    id={fileInputId}
                    type="file"
                    multiple
                    accept=".pdf,application/pdf"
                    onChange={handleFileChange}
                    className="sr-only"
                  />
                </label>

                <p className="text-xs leading-relaxed text-muted-foreground">
                  {formatTemplate(strings["try.limits"], {
                    files: limits.maxFiles,
                    mb: limits.maxFileMb,
                    pages: limits.maxPagesPerFile,
                    total: limits.maxPagesTotal,
                  })}
                </p>
              </CardContent>
            </Card>

            {sandboxStatus !== null || hasAnyFileRow ? (
              <Card>
                <CardContent className="space-y-4">
                  {sandboxStatus !== null ? (
                    <div className="space-y-3">
                      <div className="space-y-1.5">
                        <div className="flex items-baseline justify-between gap-2 text-sm">
                          <span id={pagesLabelId} className="font-medium text-foreground">
                            {strings["try.pages"]}
                          </span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {formatTemplate(strings["try.pages.value"], {
                              used: pagesUsed,
                              max: pagesMax,
                            })}
                          </span>
                        </div>
                        <div
                          role="progressbar"
                          aria-labelledby={pagesLabelId}
                          aria-valuemin={0}
                          aria-valuenow={pagesUsed}
                          aria-valuemax={pagesMax}
                          className="h-2 w-full overflow-hidden rounded-full bg-muted"
                        >
                          <div
                            className="h-full rounded-full bg-primary transition-[width] duration-200"
                            style={{ width: `${progressPercent}%` }}
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm">
                        <div className="flex items-baseline gap-2">
                          <span className="font-medium text-foreground">
                            {strings["try.files"]}
                          </span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {formatTemplate(strings["try.pages.value"], {
                              used: sandboxStatus.budget.files.used,
                              max: sandboxStatus.budget.files.max,
                            })}
                          </span>
                        </div>
                        <span className="font-mono text-xs text-muted-foreground">
                          {formatTemplate(strings["try.expires"], {
                            hours: hoursLeft(sandboxStatus.expires_at),
                          })}
                        </span>
                      </div>
                    </div>
                  ) : null}

                  {hasAnyFileRow ? (
                    <ul
                      role="list"
                      aria-label={strings["try.files"]}
                      className={cn(
                        "divide-y divide-border",
                        sandboxStatus !== null && "border-t border-border pt-2",
                      )}
                    >
                      {storedFiles.map((file) => {
                        let statusText: string;
                        let statusClass = "text-muted-foreground";
                        let icon = (
                          <Clock
                            className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                            aria-hidden="true"
                          />
                        );

                        if (file.status === "pending") {
                          statusText = strings["try.status.waiting"];
                        } else if (file.status === "processing") {
                          statusText = strings["try.status.reading"];
                          statusClass = "text-foreground";
                          icon = (
                            <Loader2
                              className="mt-0.5 size-4 shrink-0 animate-spin text-primary"
                              aria-hidden="true"
                            />
                          );
                        } else if (file.status === "ready") {
                          statusText = formatTemplate(strings["try.status.ready"], {
                            pages: file.page_count ?? 0,
                          });
                          statusClass = "text-[var(--state-ready)]";
                          icon = (
                            <CheckCircle2
                              className="mt-0.5 size-4 shrink-0 text-[var(--state-ready)]"
                              aria-hidden="true"
                            />
                          );
                        } else {
                          statusText = formatTemplate(strings["try.status.rejected"], {
                            reason: formatTryReason(file.failure_reason, lang, limits),
                          });
                          statusClass = "text-[var(--state-error)]";
                          icon = (
                            <XCircle
                              className="mt-0.5 size-4 shrink-0 text-[var(--state-error)]"
                              aria-hidden="true"
                            />
                          );
                        }

                        return (
                          <li
                            key={file.id}
                            className="flex items-start gap-2.5 py-2.5 first:pt-1 last:pb-0"
                          >
                            {icon}
                            <div className="flex min-w-0 flex-1 flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3">
                              <span className="min-w-0 text-sm font-medium text-foreground [overflow-wrap:anywhere]">
                                {file.title}
                              </span>
                              <span
                                className={cn(
                                  "min-w-0 text-xs leading-relaxed [overflow-wrap:anywhere] sm:text-right",
                                  statusClass,
                                )}
                              >
                                {statusText}
                              </span>
                            </div>
                          </li>
                        );
                      })}

                      {localRows.map((row) => {
                        let statusText: string;
                        let statusClass = "text-muted-foreground";
                        let icon = (
                          <Clock
                            className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                            aria-hidden="true"
                          />
                        );

                        if (row.state === "waiting") {
                          statusText = strings["try.status.waiting"];
                        } else if (row.state === "reading") {
                          statusText = strings["try.status.reading"];
                          statusClass = "text-foreground";
                          icon = (
                            <Loader2
                              className="mt-0.5 size-4 shrink-0 animate-spin text-primary"
                              aria-hidden="true"
                            />
                          );
                        } else {
                          statusText = formatTemplate(strings["try.status.rejected"], {
                            reason: formatTryReason(row.reasonCode, lang, limits),
                          });
                          statusClass = "text-[var(--state-error)]";
                          icon = (
                            <XCircle
                              className="mt-0.5 size-4 shrink-0 text-[var(--state-error)]"
                              aria-hidden="true"
                            />
                          );
                        }

                        return (
                          <li
                            key={`local-${row.localId}`}
                            className="flex items-start gap-2.5 py-2.5 first:pt-1 last:pb-0"
                          >
                            {icon}
                            <div className="flex min-w-0 flex-1 flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3">
                              <span className="min-w-0 text-sm font-medium text-foreground [overflow-wrap:anywhere]">
                                {row.name}
                              </span>
                              <span
                                className={cn(
                                  "min-w-0 text-xs leading-relaxed [overflow-wrap:anywhere] sm:text-right",
                                  statusClass,
                                )}
                              >
                                {statusText}
                              </span>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  ) : null}
                </CardContent>
              </Card>
            ) : null}
          </div>

          {hasReadyFile ? (
            <div className="min-w-0 lg:sticky lg:top-6">
              <EmbedChat
                key={trial.key}
                assistantKey={trial.key}
                turnstileSiteKey={turnstileSiteKey}
                questionMaxChars={questionMaxChars}
                inline
                emptyText={strings["try.chat.empty"]}
              />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
