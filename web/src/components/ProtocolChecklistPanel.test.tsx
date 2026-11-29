import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider, useTranslations } from "next-intl";
import { expect, test } from "vitest";

import messages from "../../messages/id.json";
import { ProtocolChecklistPanel } from "./ProtocolChecklistPanel";

function Harness({ draftHash }: { draftHash: string }) {
  const t = useTranslations("protocol");
  return (
    <ProtocolChecklistPanel
      t={t}
      items={[]}
      runId="r-1"
      protocolId={1}
      draftHash={draftHash}
      controls={{
        start: async () => undefined,
        withdraw: async () => undefined,
        write: async () => undefined,
        remove: async () => undefined,
        edit: async () => undefined,
        answer: async () => undefined,
        submit: async () => undefined,
        writeInline: async () => ({ ok: true }),
        removeInline: async () => ({ ok: true }),
        editInline: async () => ({ ok: true }),
        answerInline: async () => ({ ok: true }),
        updateAttributesInline: async () => ({ ok: true }),
        mapInline: async () => ({ ok: true }),
        giveReasonInline: async () => ({ ok: true }),
      }}
    />
  );
}

test("submit dialog displays draftHash content hash preview", () => {
  const draftHash = "abcdef0123456789".repeat(4);
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <Harness draftHash={draftHash} />
    </NextIntlClientProvider>,
  );

  fireEvent.click(screen.getByRole("button", { name: messages.protocol.submit }));
  expect(screen.getByText(/abcdef012345/)).toBeTruthy();
});
