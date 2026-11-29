"use client";

import type { ButtonHTMLAttributes } from "react";
import { useFormStatus } from "react-dom";

import { Button, type ButtonSize, type ButtonVariant } from "./ui";

/** Thin client island wrapping Button with `useFormStatus()` pending state. */
export function SubmitButton({
  variant,
  size,
  disabled,
  children,
  ...props
}: {
  variant?: ButtonVariant;
  size?: ButtonSize;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  const { pending } = useFormStatus();
  const isDisabled = Boolean(disabled) || pending;
  if (variant) {
    return (
      <Button
        {...props}
        type="submit"
        variant={variant}
        size={size}
        disabled={isDisabled}
        aria-busy={pending || undefined}
      >
        {children}
      </Button>
    );
  }
  return (
    <button {...props} type="submit" disabled={isDisabled} aria-busy={pending || undefined}>
      {children}
    </button>
  );
}
