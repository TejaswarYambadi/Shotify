import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link, type LinkProps } from "react-router";
import s from "./ui.module.css";

type Variant = "primary" | "secondary" | "ghost" | "danger";

interface Common {
  variant?: Variant;
  size?: "md" | "sm";
  iconOnly?: boolean;
}

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

function classes({ variant = "secondary", size = "md", iconOnly }: Common, extra?: string) {
  return cx(s.button, s[variant], size === "sm" && s.small, iconOnly && s.iconOnly, extra);
}

export function Button({
  variant,
  size,
  iconOnly,
  loading,
  children,
  className,
  disabled,
  type = "button",
  ...rest
}: Common & ButtonHTMLAttributes<HTMLButtonElement> & { loading?: boolean; children: ReactNode }) {
  return (
    <button
      type={type}
      className={classes({ variant, size, iconOnly }, className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading && <span className={s.spinner} aria-hidden="true" />}
      {children}
    </button>
  );
}

export function ButtonLink({ variant, size, iconOnly, className, ...rest }: Common & LinkProps) {
  return <Link className={classes({ variant, size, iconOnly }, className)} {...rest} />;
}
