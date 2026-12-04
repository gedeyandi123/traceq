import type { InputHTMLAttributes, Ref } from "react";

export const FILE_INPUT_CLASS =
  "block w-full min-w-0 cursor-pointer rounded-md border border-input-border bg-surface px-2 py-1.5 text-xs text-ink-muted transition-colors focus:border-accent disabled:cursor-not-allowed disabled:bg-sunken disabled:opacity-60 file:mr-3 file:cursor-pointer file:rounded-md file:border file:border-border-strong file:bg-sunken file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-ink hover:file:bg-border/60";

/** Styled `<input type="file">` primitive replacing raw native browser file controls. */
export function FileInput({
  ref,
  className,
  ...props
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  ref?: Ref<HTMLInputElement>;
}) {
  return (
    <input
      ref={ref}
      type="file"
      {...props}
      className={`${FILE_INPUT_CLASS} ${className ?? ""}`.trim()}
    />
  );
}
