import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import type { ReactNode } from "react";

import { pickClientMessages, ROOT_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { LOCALE } from "@/i18n/request";

/** Forwards only `ROOT_CLIENT_NAMESPACES` plus the given route-specific `namespaces` to client components. */
export async function ClientMessagesScope({
  namespaces,
  children,
}: {
  namespaces: readonly string[];
  children: ReactNode;
}) {
  const allMessages = await getMessages();
  const clientMessages = pickClientMessages(allMessages, [
    ...ROOT_CLIENT_NAMESPACES,
    ...namespaces,
  ]);
  return (
    <NextIntlClientProvider locale={LOCALE} messages={clientMessages}>
      {children}
    </NextIntlClientProvider>
  );
}
