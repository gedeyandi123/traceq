"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export const DEFAULT_POLL_MS = 2000;
export const DEFAULT_MAX_POLL_MS = 30_000;
export const DEFAULT_BACKOFF_FACTOR = 1.5;
/** Server upload/analysis job deadline (2700 s / 45 min): past it no news will come. */
export const DEFAULT_POLL_DEADLINE_MS = 2_700_000;
export const DEFAULT_MAX_LOST_TICKS = 5;

export type PollProblem = "unauthorized" | "pollLost" | "pollTimeout";

export type PollTickResult =
  | { kind: "ok"; changed?: boolean; done?: boolean }
  | { kind: "unauthorized" }
  | { kind: "lost" }
  | { kind: "aborted" };

export interface UseJobPollingOptions {
  /** Whether there is at least one open (queued/running) job to poll. */
  enabled: boolean;
  /** Performs one poll cycle using the provided AbortSignal. */
  poll: (signal: AbortSignal) => Promise<PollTickResult>;
  /** Optional key whose change restarts the polling loop (e.g. equipment id). */
  resetKey?: string;
  initialDelayMs?: number;
  maxDelayMs?: number;
  backoffFactor?: number;
  deadlineMs?: number;
  maxLostTicks?: number;
}

export interface UseJobPollingState {
  pollProblem: PollProblem | null;
  pollStopped: boolean;
  /** Reset stopped/error state and restart polling with a fresh delay & deadline. */
  restart: () => void;
  /** Stop polling permanently until `restart()` is called. */
  stop: (problem?: PollProblem) => void;
}

/**
 * Shared visibility-aware exponential-backoff job polling hook.
 *
 * - Polls while `enabled` is true and not stopped.
 * - Pauses timers and aborts in-flight requests when the document is hidden,
 *   then triggers an immediate poll when visible again.
 * - Stops cleanly when `poll` returns `{ kind: "ok", done: true }` or `enabled` turns false.
 * - Stops with `pollProblem` on 401 (`unauthorized`), `maxLostTicks` consecutive failures
 *   (`pollLost`), or exceeding `deadlineMs` (`pollTimeout`).
 * - Does not trigger re-renders when a poll succeeds without changing state.
 */
export function useJobPolling({
  enabled,
  poll,
  resetKey,
  initialDelayMs = DEFAULT_POLL_MS,
  maxDelayMs = DEFAULT_MAX_POLL_MS,
  backoffFactor = DEFAULT_BACKOFF_FACTOR,
  deadlineMs = DEFAULT_POLL_DEADLINE_MS,
  maxLostTicks = DEFAULT_MAX_LOST_TICKS,
}: UseJobPollingOptions): UseJobPollingState {
  const [pollProblem, setPollProblem] = useState<PollProblem | null>(null);
  const [pollStopped, setPollStopped] = useState(false);
  const [pollEpoch, setPollEpoch] = useState(0);

  const pollRef = useRef(poll);
  useEffect(() => {
    pollRef.current = poll;
  }, [poll]);

  const restart = useCallback(() => {
    setPollStopped(false);
    setPollProblem(null);
    setPollEpoch((n) => n + 1);
  }, []);

  const stop = useCallback((problem?: PollProblem) => {
    setPollStopped(true);
    if (problem !== undefined) {
      setPollProblem(problem);
    }
  }, []);

  useEffect(() => {
    if (!enabled || pollStopped) return;

    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let abortController: AbortController | null = null;
    let delay = initialDelayMs;
    let lostTicks = 0;
    const startedAt = Date.now();

    const failStop = (problem: PollProblem) => {
      cancelled = true;
      clearTimeout(timer);
      timer = undefined;
      abortController?.abort();
      setPollStopped(true);
      setPollProblem(problem);
    };

    const tick = async () => {
      if (cancelled || inFlight) return;
      if (Date.now() - startedAt >= deadlineMs) {
        failStop("pollTimeout");
        return;
      }
      if (document.visibilityState === "hidden") return;

      inFlight = true;
      const controller = new AbortController();
      abortController = controller;
      let outcome: PollTickResult;
      try {
        outcome = await pollRef.current(controller.signal);
      } catch {
        outcome =
          cancelled || controller.signal.aborted ? { kind: "aborted" } : { kind: "lost" };
      } finally {
        inFlight = false;
        if (abortController === controller) abortController = null;
      }

      if (cancelled || controller.signal.aborted || outcome.kind === "aborted") {
        return;
      }

      if (outcome.kind === "unauthorized") {
        failStop("unauthorized");
        return;
      }

      if (outcome.kind === "lost") {
        lostTicks += 1;
        if (lostTicks >= maxLostTicks) {
          failStop("pollLost");
          return;
        }
      } else {
        lostTicks = 0;
        setPollProblem((prev) => (prev === null ? prev : null));
        if (outcome.changed) {
          delay = initialDelayMs;
        }
        if (outcome.done) {
          cancelled = true;
          return;
        }
      }

      delay = Math.min(delay * backoffFactor, maxDelayMs);
      if (!cancelled) {
        timer = setTimeout(tick, delay);
      }
    };

    const onVisibilityChange = () => {
      if (cancelled) return;
      if (document.visibilityState === "hidden") {
        clearTimeout(timer);
        timer = undefined;
        abortController?.abort();
      } else {
        clearTimeout(timer);
        timer = undefined;
        if (!inFlight) void tick();
      }
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    if (document.visibilityState !== "hidden") {
      timer = setTimeout(tick, delay);
    }

    return () => {
      cancelled = true;
      clearTimeout(timer);
      abortController?.abort();
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [
    enabled,
    pollStopped,
    pollEpoch,
    resetKey,
    initialDelayMs,
    maxDelayMs,
    backoffFactor,
    deadlineMs,
    maxLostTicks,
  ]);

  return { pollProblem, pollStopped, restart, stop };
}
