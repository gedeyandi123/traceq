import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { signOutAction } from "@/auth/actions";
import { isOidcMode } from "@/auth/oidc";
import { currentSession } from "@/auth/session";
import { RunShell } from "@/components/RunShell";
import { signedOutPrompt } from "@/components/signedOutPrompt";
import type { RunSidebarBadges } from "@/components/RunSidebar";
import { fetchDecisionCounts, fetchExecution, fetchProtocol, fetchRounds, fetchRun } from "@/runs/fetchers";

export default async function RunWorkspaceLayout({
  params,
  children,
}: {
  params: Promise<{ runId: string }>;
  children: ReactNode;
}) {
  const { runId } = await params;
  // The run routes need a token: signed out, no run screen can load, so none is rendered.
  const session = await currentSession();
  if (session === null) {
    return await signedOutPrompt(`/runs/${encodeURIComponent(runId)}`);
  }
  const [run, counts, protocolRes, roundsRes, executionRes] = await Promise.all([
    fetchRun(runId),
    fetchDecisionCounts(runId),
    fetchProtocol(runId),
    fetchRounds(runId),
    fetchExecution(runId),
  ]);

  if (!run) notFound();

  const protocolStatus = protocolRes.kind === "ok" ? protocolRes.data.status : null;
  const currentRound =
    roundsRes.kind === "ok"
      ? (roundsRes.data.rounds.find((r) => r.id === roundsRes.data.current_round_id) ?? null)
      : null;
  const executionData =
    protocolStatus === "approved" && executionRes.kind === "ok" ? executionRes.data : null;
  const openDeviations = executionData
    ? executionData.deviations.filter((d) => d.status !== "closed").length
    : undefined;

  const badges: RunSidebarBadges = {
    ...(counts
      ? {
          matrix: counts.coverage.undecided + counts.coverage.changed,
          findings:
            counts.check.undecided +
            counts.check.changed +
            counts.ai.undecided +
            counts.ai.changed,
          draft: counts.draft.undecided + counts.draft.changed,
        }
      : {}),
    executionStatus: executionData?.status ?? null,
    openDeviations,
    roundBadge: currentRound
      ? { roundNumber: currentRound.round_number, status: currentRound.status }
      : null,
  };

  return (
    <RunShell
      run={run}
      badges={badges}
      protocolStatus={protocolStatus}
      session={session}
      oidcMode={isOidcMode()}
      signOutAction={signOutAction}
    >
      {children}
    </RunShell>
  );
}
