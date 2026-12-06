/** Tiny haptic tick on phones that support it (Android). Silently does nothing elsewhere. */
export function tick(ms = 8) {
  try {
    if (matchMedia('(pointer: coarse)').matches) navigator.vibrate?.(ms)
  } catch {
    /* not supported */
  }
}
