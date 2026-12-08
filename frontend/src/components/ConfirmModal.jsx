import { useEffect, useRef } from "react";
import Icon from "./Icon";

/**
 * ConfirmModal — accessible replacement for window.confirm().
 *
 * Props:
 *   open        {boolean}   Show/hide the modal.
 *   title       {string}    Heading text.
 *   message     {string}    Body message.
 *   confirmLabel{string}    Label for the destructive confirm button (default "Delete").
 *   onConfirm   {function}  Called when the user confirms.
 *   onCancel    {function}  Called when the user cancels or presses Escape.
 */
function ConfirmModal({ open, title, message, confirmLabel = "Delete", onConfirm, onCancel }) {
  const cancelRef = useRef(null);

  // Focus the Cancel button when the modal opens (safe default).
  useEffect(() => {
    if (open) {
      const id = setTimeout(() => cancelRef.current?.focus(), 50);
      return () => clearTimeout(id);
    }
  }, [open]);

  // Close on Escape key.
  useEffect(() => {
    if (!open) return;
    const handler = (event) => { if (event.key === "Escape") onCancel?.(); };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" role="presentation" onClick={(e) => { if (e.target === e.currentTarget) onCancel?.(); }}>
      <div className="modal-dialog" role="alertdialog" aria-modal="true" aria-labelledby="confirm-modal-title" aria-describedby="confirm-modal-desc">
        <div className="modal-header">
          <span className="modal-icon modal-icon--danger"><Icon name="warning" size={20} /></span>
          <h2 id="confirm-modal-title">{title}</h2>
        </div>
        <p id="confirm-modal-desc" className="modal-body">{message}</p>
        <div className="modal-actions">
          <button type="button" className="btn btn--secondary btn--sm" ref={cancelRef} onClick={onCancel}>Cancel</button>
          <button type="button" className="btn btn--danger btn--sm" onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

export default ConfirmModal;

\n