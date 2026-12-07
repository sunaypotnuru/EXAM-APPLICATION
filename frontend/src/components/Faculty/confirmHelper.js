export function executeWithConfirm({
  title,
  message,
  confirmText = 'Delete Permanently',
  confirmStyle = 'danger',
  storageKey = 'uai_skip_delete_confirm',
  onConfirm,
  setConfirmModal,
}) {
  try {
    if (storageKey && localStorage.getItem(storageKey) === 'true') {
      onConfirm();
      return;
    }
  } catch {
    /* ignore localStorage errors */
  }

  setConfirmModal({
    title,
    message,
    confirmText,
    confirmStyle,
    storageKey,
    onConfirm,
  });
}
