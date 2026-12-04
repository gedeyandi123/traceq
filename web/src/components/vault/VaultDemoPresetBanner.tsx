"use client";

import { Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { DemoPresetsView, VaultView } from "@/api/client";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/ui";

import { problemOfStatus, type UploadProblem } from "./vaultHelpers";

interface VaultDemoPresetBannerProps {
  demoPreset: DemoPresetsView;
  currentEquipment: string;
  protocolLocked: boolean;
  onLoaded: (fresh: VaultView) => void;
}

/** Demo Preset helper card shown only when GET /demo/presets reports `enabled: true`. */
export function VaultDemoPresetBanner({
  demoPreset,
  currentEquipment,
  protocolLocked,
  onLoaded,
}: VaultDemoPresetBannerProps) {
  const t = useTranslations("vault");
  const router = useRouter();
  const [presetBusy, setPresetBusy] = useState(false);
  const [presetProblem, setPresetProblem] = useState<UploadProblem | null>(null);

  async function handleLoadDemoPreset() {
    if (!demoPreset.enabled || presetBusy) return;
    setPresetBusy(true);
    setPresetProblem(null);
    try {
      const res = await fetch(
        `/api/demo/presets/${encodeURIComponent(demoPreset.equipment)}/load-vault`,
        { method: "POST" },
      );
      if (res.ok) {
        const fresh = (await res.json()) as VaultView;
        if (fresh.equipment === currentEquipment) {
          onLoaded(fresh);
        } else {
          router.push(`/equipment/${encodeURIComponent(fresh.equipment)}/documents`);
        }
      } else {
        setPresetProblem(problemOfStatus(res.status));
      }
    } catch {
      setPresetProblem("failed");
    } finally {
      setPresetBusy(false);
    }
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-info-edge bg-info-soft px-3.5 py-2 text-xs">
        <div className="min-w-0 flex-1 basis-60">
          <p className="m-0 font-semibold text-ink">
            {t("demoPresetTitle", { equipment: demoPreset.equipment })}
          </p>
          <p className="mt-0.5 mb-0 text-ink-muted">
            {t("demoPresetDesc", {
              equipment: demoPreset.equipment,
              count: demoPreset.corpus_document_count,
            })}
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          type="button"
          disabled={presetBusy || protocolLocked}
          onClick={handleLoadDemoPreset}
        >
          <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
          <span>
            {presetBusy
              ? t("loadingPreset")
              : t("loadPresetCta", { equipment: demoPreset.equipment })}
          </span>
        </Button>
      </div>

      {presetProblem !== null && (
        <Alert tone="fail" role="alert" title={t(`problem.${presetProblem}`)} />
      )}
    </>
  );
}
