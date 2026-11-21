/** After a failed submit, move focus to the first invalid field (WIG: focus first error).
 *  Runs after React has rendered the aria-invalid attributes. */
export function focusFirstError(form: HTMLElement | null): void {
  requestAnimationFrame(() => {
    form?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  });
}
