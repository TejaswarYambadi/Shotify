import { useId, type InputHTMLAttributes, type ReactNode, type Ref } from "react";
import { cx } from "./Button";
import s from "./ui.module.css";

interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "id"> {
  label: string;
  optional?: boolean;
  hint?: ReactNode;
  /** Positive live feedback (e.g. "Alias available"), shown instead of the hint. */
  success?: ReactNode;
  error?: string | null;
  mono?: boolean;
  prefix?: string;
  ref?: Ref<HTMLInputElement>;
}

/** Labelled input with hint and inline error wired through aria-describedby. */
export function Field({ label, optional, hint, success, error, mono, prefix, className, ref, ...input }: FieldProps) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;
  const describedBy = [error ? errId : null, hint || success ? hintId : null].filter(Boolean).join(" ") || undefined;

  const control = (
    <input
      ref={ref}
      id={id}
      className={cx(s.input, mono && s.inputMono, className)}
      aria-invalid={error ? true : undefined}
      aria-describedby={describedBy}
      {...input}
    />
  );

  return (
    <div className={s.field}>
      <label className={s.label} htmlFor={id}>
        {label} {optional && <span className={s.optional}>(optional)</span>}
      </label>
      {prefix ? (
        <div className={s.inputGroup}>
          <span className={s.inputPrefix} aria-hidden="true">
            {prefix}
          </span>
          {control}
        </div>
      ) : (
        control
      )}
      {error && (
        <p id={errId} className={s.error}>
          {error}
        </p>
      )}
      {success ? (
        <p id={hintId} className={s.hintGood} aria-live="polite">
          {success}
        </p>
      ) : hint ? (
        <p id={hintId} className={s.hint} aria-live="polite">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
