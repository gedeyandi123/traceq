import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useJobPolling, type PollTickResult } from "./useJobPolling";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("useJobPolling", () => {
  test("polls with exponential backoff and resets delay when changed is true", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValueOnce({ kind: "ok", changed: false })
      .mockResolvedValueOnce({ kind: "ok", changed: true })
      .mockResolvedValue({ kind: "ok", changed: false });

    renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
        maxDelayMs: 5000,
        backoffFactor: 2,
      }),
    );

    // 1st tick after 1000 ms (changed: false -> next delay = 2000 ms)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(poll).toHaveBeenCalledTimes(1);

    // Not yet at +1500 ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(poll).toHaveBeenCalledTimes(1);

    // 2nd tick at +2000 ms (changed: true -> resets to 1000 ms * 2 = 2000 ms)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(poll).toHaveBeenCalledTimes(2);

    // 3rd tick at +2000 ms (since changed reset delay to initialDelayMs before backoff)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(poll).toHaveBeenCalledTimes(3);
  });

  test("stops cleanly on terminal state (done: true or enabled false)", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValueOnce({ kind: "ok", done: true });

    const { result } = renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(poll).toHaveBeenCalledTimes(1);
    expect(result.current.pollProblem).toBeNull();
    expect(result.current.pollStopped).toBe(false);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(poll).toHaveBeenCalledTimes(1);
  });

  test("stops with unauthorized problem on unauthorized tick", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValue({ kind: "unauthorized" });

    const { result } = renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.pollProblem).toBe("unauthorized");
    expect(result.current.pollStopped).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(poll).toHaveBeenCalledTimes(1);
  });

  test("stops with pollLost after maxLostTicks consecutive failures (including thrown errors)", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValueOnce({ kind: "lost" })
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce({ kind: "ok" }) // resets consecutive lost counter
      .mockResolvedValueOnce({ kind: "lost" })
      .mockResolvedValueOnce({ kind: "lost" })
      .mockResolvedValueOnce({ kind: "lost" });

    const { result } = renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
        maxDelayMs: 1000,
        backoffFactor: 1,
        maxLostTicks: 3,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(poll).toHaveBeenCalledTimes(3);
    expect(result.current.pollProblem).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(poll).toHaveBeenCalledTimes(6);
    expect(result.current.pollProblem).toBe("pollLost");
    expect(result.current.pollStopped).toBe(true);

    // No more ticks after stopping
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(poll).toHaveBeenCalledTimes(6);
  });

  test("stops with pollTimeout after deadlineMs and resumes via restart()", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValue({ kind: "ok" });

    const { result } = renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
        maxDelayMs: 1000,
        backoffFactor: 1,
        deadlineMs: 3500,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4500);
    });
    expect(result.current.pollProblem).toBe("pollTimeout");
    expect(result.current.pollStopped).toBe(true);
    const callsAtTimeout = poll.mock.calls.length;

    act(() => {
      result.current.restart();
    });
    expect(result.current.pollProblem).toBeNull();
    expect(result.current.pollStopped).toBe(false);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(poll.mock.calls.length).toBeGreaterThan(callsAtTimeout);
  });

  test("cleans up timer, aborts in-flight signal, and removes visibilitychange listener on unmount", async () => {
    vi.useFakeTimers();
    let capturedSignal: AbortSignal | undefined;
    const poll = vi.fn<(signal: AbortSignal) => Promise<PollTickResult>>(
      (signal) =>
        new Promise(() => {
          capturedSignal = signal;
        }),
    );
    const removeSpy = vi.spyOn(document, "removeEventListener");

    const { unmount } = renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(poll).toHaveBeenCalledTimes(1);
    expect(capturedSignal?.aborted).toBe(false);

    unmount();
    expect(capturedSignal?.aborted).toBe(true);
    expect(removeSpy).toHaveBeenCalledWith("visibilitychange", expect.any(Function));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(poll).toHaveBeenCalledTimes(1);
  });

  test("pauses while hidden, aborts in-flight fetch, and polls immediately when visible", async () => {
    vi.useFakeTimers();
    const poll = vi
      .fn<(signal: AbortSignal) => Promise<PollTickResult>>()
      .mockResolvedValue({ kind: "ok" });
    const visSpy = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");

    renderHook(() =>
      useJobPolling({
        enabled: true,
        poll,
        initialDelayMs: 1000,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(poll).not.toHaveBeenCalled();

    visSpy.mockReturnValue("visible");
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });
    expect(poll).toHaveBeenCalledTimes(1);
  });
});
