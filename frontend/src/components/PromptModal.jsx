import { useEffect, useRef, useState } from "react";
import Icon from "./Icon";

/**
 * PromptModal — accessible replacement for window.prompt().
 *
 * Props:
 *   open         {boolean}   Show/hide the modal.
 *   title        {string}    Heading text.
 *   label        {string}    Input label text.
 *   placeholder  {string}    Input placeholder.
 *   initialValue {string}    Pre-filled value.
 *   confirmLabel {string}    Label for the submit button (default "Save").
 *   onConfirm    {function}  Called with the new string value.
 *   onCancel     {function}  Called when the user cancels or presses Escape.
 */
function PromptModal({ open, title, label, placeholder = "", initialValue = "", confirmLabel = "Save", onConfirm, onCancel }) {
  const [value, setValue] = useState(initialValue);
  const inputRef = useRef(null);

  // Reset and focus when the modal opens.
  useEffect(() => {
    if (open) {
      setValue(initialValue);
      const id = setTimeout(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      }, 50);
      return () => clearTimeout(id);
    }
  }, [open, initialValue]);

  // Close on Escape key.
  useEffect(() => {
    if (!open) return;
    const handler = (event) => { if (event.key === "Escape") onCancel?.(); };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onCancel]);

  if (!open) return null;

  const submit = () => {
    const trimmed = value.trim();
    if (!trimmed) return;
    onConfirm?.(trimmed);
  };

  return (
    <div className="modal-backdrop" role="presentation" onClick={(e) => { if (e.target === e.currentTarget) onCancel?.(); }}>
      <div className="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="prompt-modal-title">
        <div className="modal-header">
          <span className="modal-icon modal-icon--primary"><Icon name="more" size={20} /></span>
          <h2 id="prompt-modal-title">{title}</h2>
        </div>
        <div className="modal-body">
          <label className="modal-input-label" htmlFor="prompt-modal-input">{label}</label>
          <input
            id="prompt-modal-input"
            className="form-input"
            ref={inputRef}
            type="text"
            value={value}
            placeholder={placeholder}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }}
            maxLength={160}
          />
          <small className="modal-char-count">{value.length} / 160</small>
        </div>
        <div className="modal-actions">
          <button type="button" className="btn btn--secondary btn--sm" onClick={onCancel}>Cancel</button>
          <button type="button" className="btn btn--primary btn--sm" disabled={!value.trim()} onClick={submit}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

export default PromptModal;

\n