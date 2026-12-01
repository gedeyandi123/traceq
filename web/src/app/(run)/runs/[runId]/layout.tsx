import { getTranslations } from "next-intl/server";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { signOutAction } from "@/auth/actions";
import { isOidcMode } from "@/auth/oidc";
import { currentSession } from "@/auth/session";
import { BrandMark } from "@/components/BrandMark";
import { RunShell } from "@/components/RunShell";
import type { RunSidebarBadges } from "@/components/RunSidebar";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { buttonClasses, EmptyState } from "@/components/ui/ui";
import {
  fetchDecisionCounts,
  fetchExecution,
  fetchProtocol,
  fetchRounds,
  fetchRun,
} from "@/runs/fetchers";

async function renderRunFallbackShell(title: string, content: ReactNode) {
  const app = await getTranslations("app");
  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="sticky top-0 z-30 border-b border-border bg-surface">
        <div className="mx-auto flex h-12 max-w-[1280px] items-center justify-between px-4 sm:px-6">
          <Link
            href="/"
            className="inline-flex shrink-0 items-center gap-2 text-sm font-bold text-ink no-underline hover:text-accent"
          >
            <BrandMark />
            <span>{app("title")}</span>
          </Link>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 sm:px-6">
        <div className="space-y-4">
          <h1 className="m-0 text-xl font-bold tracking-tight text-ink">{title}</h1>
          {content}
        </div>
      </main>
    </div>
  );
}

async function renderSignedOutRunShell(nextPath: string) {
  const [runs, signin] = await Promise.all([
    getTranslations("runs"),
    getTranslations("signin"),
  ]);
  const oidcMode = isOidcMode();
  return renderRunFallbackShell(
    runs("signedOutTitle"),
    <SignedOutAlert
      message={runs("signedOutBody")}
      signInHref={`/signin?next=${encodeURIComponent(nextPath)}`}
      signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
    />,
  );
}

async function renderUnavailableRunShell(retryHref: string) {
  const [runs, ui] = await Promise.all([getTranslations("runs"), getTranslations("ui")]);
  return renderRunFallbackShell(
    runs("unavailableTitle"),
    <EmptyState title={runs("unavailableTitle")}>
      <p className="m-0 mb-3">{runs("unavailable")}</p>
      <a href={retryHref} className={buttonClasses("primary", "md", "no-underline")}>
        {ui("retry")}
      </a>
    </EmptyState>,
  );
}

export default async function RunWorkspaceLayout({
  params,
  children,
}: {
  params: Promise<{ runId: string }>;
  children: ReactNode;
}) {
  const { runId } = await params;
  const runPath = `/runs/${encodeURIComponent(runId)}`;

  // The run routes need a token: signed out, no run screen can load, so none is rendered.
  const session = await currentSession();
  if (session === null) {
    return renderSignedOutRunShell(runPath);
  }

  const [runRes, counts, protocolRes, roundsRes, executionRes] = await Promise.all([
    fetchRun(runId),
    fetchDecisionCounts(runId),
    fetchProtocol(runId),
    fetchRounds(runId),
    fetchExecution(runId),
  ]);

  if (runRes.kind === "unauthorized") {
    return renderSignedOutRunShell(runPath);
  }
  if (runRes.kind === "not_found") {
    notFound();
  }
  if (runRes.kind === "unavailable") {
    return renderUnavailableRunShell(runPath);
  }

  const run = runRes.data;

  const protocolStatus = protocolRes.kind === "ok" ? protocolRes.data.status : null;
  const currentRound =
    roundsRes.kind === "ok"
      ? (roundsRes.data.rounds.find((r) => r.id === roundsRes.data.current_round_id) ?? null)
      : null;
  const executionData =
    protocolStatus === "approved" && executionRes.kind === "ok" ? executionRes.data : null;
  const openDeviations = executionData
    ? executionData.deviations.filter((d) => d.status === "open").length
    : undefined;
  const submittedDeviations = executionData
    ? executionData.deviations.filter((d) => d.status === "submitted").length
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
    submittedDeviations,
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
