import { redirect } from "next/navigation";

/** Canonical Equipment Registry lives at `/` (UX-10). */
export default async function EquipmentPage() {
  redirect("/");
}
