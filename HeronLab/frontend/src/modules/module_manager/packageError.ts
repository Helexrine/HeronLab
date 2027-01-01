import type { Translate, TranslationKey } from "../../i18n";

const CODES = [
  "not_a_package",
  "damaged",
  "signature",
  "changed",
  "needs_new_app",
  "needs_new_module",
  "data_too_new",
  "built_in",
  "no_previous",
  "crashed",
] as const;

/** The text for a reason the backend gives (``backend/core/module_package.py``). */
export function packageError(code: string, message: string, t: Translate): string {
  const known = CODES.find((other) => other === code);
  return known ? t(`modules.install.error.${known}` satisfies TranslationKey) : message;
}
