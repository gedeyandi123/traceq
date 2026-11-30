export type RoleFlags = {
  mayDecide: boolean;
  mayApprove: boolean;
  mayExecute: boolean;
  mayWitness: boolean;
};

export type RoleKey = "canDecide" | "canApprove" | "canExecute" | "canWitness" | "readOnly";

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w.charAt(0))
    .join("")
    .toUpperCase();
}

export function resolveRoleKeys(flags: RoleFlags): RoleKey[] {
  const active: RoleKey[] = [];
  if (flags.mayDecide) active.push("canDecide");
  if (flags.mayApprove) active.push("canApprove");
  if (flags.mayExecute) active.push("canExecute");
  if (flags.mayWitness) active.push("canWitness");
  return active.length > 0 ? active : ["readOnly"];
}

export function resolveRoleKey(flags: RoleFlags): RoleKey {
  return resolveRoleKeys(flags)[0] ?? "readOnly";
}

export function resolveRoleSummary(
  flags: RoleFlags,
  t: (key: RoleKey) => string,
): string {
  return resolveRoleKeys(flags).map(t).join(" · ");
}
