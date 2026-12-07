const activeBackdropTargets = new WeakSet();

/**
 * Return backdrop event handlers that dismiss a dialog only when both pointer
 * press (`mousedown`) and release (`click`) occur directly on the backdrop element.
 * Prevents accidental closes from misclicks dragged off-backdrop or from
 * dragging text selections out of the modal card.
 */
export function backdropDismissHandlers(onDismiss, disabled = false) {
  return {
    onMouseDown: (e) => {
      if (!disabled && e.target === e.currentTarget) {
        activeBackdropTargets.add(e.currentTarget);
      } else {
        activeBackdropTargets.delete(e.currentTarget);
      }
    },
    onClick: (e) => {
      const startedHere = activeBackdropTargets.has(e.currentTarget);
      activeBackdropTargets.delete(e.currentTarget);
      if (startedHere && !disabled && e.target === e.currentTarget && onDismiss) {
        onDismiss();
      }
    },
  };
}
