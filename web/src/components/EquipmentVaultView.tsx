"use client";

import { ArrowRight } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import type { DemoPresetsView, VaultView } from "@/api/client";
import { Alert } from "@/components/ui/Alert";
import { buttonClasses } from "@/components/ui/ui";
import { VaultAnalysisPanel } from "@/components/vault/VaultAnalysisPanel";
import { VaultDemoPresetBanner } from "@/components/vault/VaultDemoPresetBanner";
import { VaultDocumentsTable } from "@/components/vault/VaultDocumentsTable";
import { VaultUploadForm } from "@/components/vault/VaultUploadForm";
import {
  problemOfStatus,
  vaultChanged,
  type UploadProblem,
} from "@/components/vault/vaultHelpers";
import { useJobPolling } from "@/hooks/useJobPolling";

/** Reference Document Vault Workbench (`/equipment/[equipment]/documents`). */
export function EquipmentVaultView({
  initial,
  mayDecide,
  demoPreset = null,
  currentUserName = null,
  runCount = 0,
  latestRunId = null,
}: {
  initial: VaultView;
  mayDecide: boolean;
  demoPreset?: DemoPresetsView | null;
  currentUserName?: string | null;
  runCount?: number;
  latestRunId?: string | null;
}) {
  const t = useTranslations("vault");

  const [vault, setVault] = useState<VaultView>(initial);
  const vaultRef = useRef(vault);
  useEffect(() => {
    vaultRef.current = vault;
  }, [vault]);

  const [analyzeBusy, setAnalyzeBusy] = useState(false);
  const [analyzeProblem, setAnalyzeProblem] = useState<UploadProblem | null>(null);
  const [cancellingId, setCancellingId] = useState<number | null>(null);

  const hasOpenJob = vault.jobs.some((j) => j.status === "queued" || j.status === "running");

  const { pollProblem, restart: restartPolling } = useJobPolling({
    enabled: hasOpenJob,
    resetKey: vault.equipment,
    poll: async (signal) => {
      const res = await fetch(
        `/api/equipment/${encodeURIComponent(vaultRef.current.equipment)}/vault`,
        { cache: "no-store", signal },
      );
      if (signal.aborted) return { kind: "aborted" };
      if (res.status === 401) return { kind: "unauthorized" };
      if (!res.ok) return { kind: "lost" };

      const fresh = (await res.json()) as VaultView;
      if (signal.aborted) return { kind: "aborted" };
      const changed = vaultChanged(vaultRef.current, fresh);
      if (changed) {
        setVault(fresh);
      }
      const stillOpen = fresh.jobs.some((j) => j.status === "queued" || j.status === "running");
      return { kind: "ok", changed, done: !stillOpen };
    },
  });

  async function refreshVault() {
    try {
      const res = await fetch(
        `/api/equipment/${encodeURIComponent(vault.equipment)}/vault`,
        { cache: "no-store" },
      );
      if (res.ok) {
        setVault((await res.json()) as VaultView);
      }
    } catch {
      // ignore transient refresh failure
    }
  }

  async function handleAnalyze() {
    if (analyzeBusy) return;
    setAnalyzeBusy(true);
    setAnalyzeProblem(null);
    try {
      const res = await fetch(
        `/api/equipment/${encodeURIComponent(vault.equipment)}/vault/analyze`,
        { method: "POST" },
      );
      if (res.status === 202) {
        restartPolling();
        await refreshVault();
      } else {
        setAnalyzeProblem(problemOfStatus(res.status));
      }
    } catch {
      setAnalyzeProblem("failed");
    } finally {
      setAnalyzeBusy(false);
    }
  }

  async function handleCancelJob(jobId: number) {
    setCancellingId(jobId);
    setAnalyzeProblem(null);
    try {
      const res = await fetch(`/api/uploads/${jobId}/cancel`, { method: "POST" });
      if (res.ok) {
        await refreshVault();
      } else {
        setAnalyzeProblem(problemOfStatus(res.status));
      }
    } catch {
      setAnalyzeProblem("failed");
    } finally {
      setCancellingId(null);
    }
  }

  const showCorpusProvenance = vault.documents.length === 0 && runCount > 0;
  const showDemoHelper =
    mayDecide &&
    demoPreset?.enabled === true &&
    (vault.equipment === demoPreset.equipment || vault.documents.length === 0);
  const hasHelperBanner = showDemoHelper && Boolean(demoPreset);

  const corpusProvenanceBanner = showCorpusProvenance ? (
    <Alert tone="info" title={t("corpusProvenanceTitle")} className="py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="m-0 min-w-0 flex-1 basis-56">{t("corpusProvenanceBody", { count: runCount })}</p>
        {latestRunId && (
          <Link
            href={`/runs/${encodeURIComponent(latestRunId)}/rounds?tab=documents`}
            className={buttonClasses("secondary", "sm", "shrink-0 no-underline")}
          >
            <span>{t("corpusProvenanceCta")}</span>
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        )}
      </div>
    </Alert>
  ) : null;

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        {/* ADR 0001 Always-visible synthetic-data & Mode Cloud warning */}
        <Alert tone="warn" title={t("cloudTitle")} className="py-2">
          {t("cloudNotice")}
        </Alert>

        {vault.protocol_locked && (
          <Alert tone="warn" title={t("protocolLockedTitle")} className="py-2">
            {t("protocolLockedBody")}
          </Alert>
        )}

        {showCorpusProvenance && hasHelperBanner && demoPreset ? (
          <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
            {corpusProvenanceBanner}
            <VaultDemoPresetBanner
              demoPreset={demoPreset}
              currentEquipment={vault.equipment}
              protocolLocked={vault.protocol_locked}
              onLoaded={setVault}
            />
          </div>
        ) : (
          <>
            {corpusProvenanceBanner}
            {/* Demo Preset Helper (shown ONLY when GET /demo/presets reports enabled: true) */}
            {hasHelperBanner && demoPreset && (
              <VaultDemoPresetBanner
                demoPreset={demoPreset}
                currentEquipment={vault.equipment}
                protocolLocked={vault.protocol_locked}
                onLoaded={setVault}
              />
            )}
          </>
        )}
      </div>

      {/* Upload Form (qualification-decider only) */}
      {mayDecide && <VaultUploadForm vault={vault} onUploaded={refreshVault} />}

      {/* Vault Documents Table */}
      <VaultDocumentsTable documents={vault.documents} />

      {/* Analysis Execution & Job Panel */}
      <VaultAnalysisPanel
        vault={vault}
        mayDecide={mayDecide}
        currentUserName={currentUserName}
        hasOpenJob={hasOpenJob}
        pollLost={pollProblem !== null}
        analyzeBusy={analyzeBusy}
        analyzeProblem={analyzeProblem}
        cancellingId={cancellingId}
        onAnalyze={handleAnalyze}
        onCancelJob={handleCancelJob}
      />
    </div>
  );
}
