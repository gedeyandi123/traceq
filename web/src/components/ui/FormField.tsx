import type { ReactNode } from "react";

/** Shared accessible label + control + hint + alert-error field wrapper. */
export function FormField({
  htmlFor,
  label,
  hint,
  hintId,
  error,
  errorId,
  required = false,
  className,
  children,
}: {
  htmlFor: string;
  label: ReactNode;
  hint?: ReactNode;
  hintId?: string;
  error?: ReactNode;
  errorId?: string;
  required?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={`flex min-w-0 flex-col gap-1 ${className ?? ""}`.trim()}>
      <label htmlFor={htmlFor} className="text-xs font-semibold text-ink">
        <span>{label}</span>
        {required && (
          <span className="ml-0.5 text-fail" aria-hidden="true">
            *
          </span>
        )}
      </label>
      {children}
      {hint !== undefined && hint !== null && hint !== false && (
        <p id={hintId} className="m-0 text-[11px] text-ink-muted">
          {hint}
        </p>
      )}
      {error !== undefined && error !== null && error !== false && (
        <p id={errorId} role="alert" className="m-0 text-[11px] font-medium text-fail">
          {error}
        </p>
      )}
    </div>
  );
}
