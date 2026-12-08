import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import AppLayout from "../components/AppLayout";
import Button from "../components/Button";
import ConfirmModal from "../components/ConfirmModal";
import Icon from "../components/Icon";
import MarkdownContent from "../components/MarkdownContent";
import PromptModal from "../components/PromptModal";
import LLMProviderSelector from "../components/LLMProviderSelector";
import { useLLMProvider } from "../hooks/useLLMProvider";
import { api } from "../lib/api";

const starterActions = [
  { label: "Summarize a document", prompt: "Create a concise summary of the selected document.", action: "summary_brief", icon: "file" },
  { label: "Extract key points", prompt: "Extract the key points from the selected document.", action: "key_points", icon: "check" },
  { label: "Compare research papers", prompt: "Compare the methodologies, datasets, reported metrics, results, and limitations in the selected papers. State when a direct comparison is not supported.", action: null, icon: "documents", needs: 2 },
  { label: "Ask across documents", prompt: "What are the shared findings and important differences across these documents? Cite each source.", action: null, needs: 2, icon: "chat" },
];

function dateGroup(value) {
  const date = new Date(value);
  const today = new Date();
  const startToday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const startDate = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const days = Math.floor((startToday - startDate) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  return "Older";
}

function groupedConversations(items, search) {
  const filtered = items.filter((item) => item.title.toLowerCase().includes(search.trim().toLowerCase()));
  const groups = new Map();
  for (const item of filtered) {
    const group = dateGroup(item.updated_at);
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(item);
  }
  return [...groups.entries()];
}

function ChatMessage({ message, onRetry, retrying }) {
  const isUser = message.role === "user";
  return (
    <article className={`chat-message-row${isUser ? " chat-message-row--user" : ""}`}>
      {!isUser && <span className="chat-message-avatar" aria-hidden="true"><Icon name="sparkles" size={17} /></span>}
      <div className={`chat-message-card${isUser ? " chat-message-card--user" : ""}`}>
        <div className="chat-message-heading"><strong>{isUser ? "You" : "DocuMind"}</strong>{!isUser && message.provider && <span className="chat-provider-badge">{message.provider === "groq" ? "Groq" : "Gemini"}</span>}{message.action && <span>{message.action.replaceAll("_", " ")}</span>}</div>
        {message.status === "pending" ? (
          <div className="chat-generating" role="status"><span className="loading-dots"><i /><i /><i /></span><span>Working with your selected documents…</span></div>
        ) : message.status === "failed" ? (
          <div className="chat-failed-message"><p>This response could not be completed.</p><Button type="button" variant="secondary" size="sm" loading={retrying === message.id} onClick={() => onRetry(message.id)}>Retry response</Button></div>
        ) : (
          <MarkdownContent content={message.content} />
        )}
        {!isUser && message.status === "complete" && message.sources?.length > 0 && (
          <details className="message-sources">
            <summary>Sources <span>{message.sources.length}</span></summary>
            <div className="message-source-list">
              {message.sources.map((source, index) => (
                <blockquote key={`${message.id}-source-${index}`}>
                  <strong>{source.document_name}{source.chunk_index !== undefined ? ` · passage ${source.chunk_index + 1}` : ""}</strong>
                  {source.text && <p>{source.text}</p>}
                  {source.kind === "document_analysis" && <p>Analysis of the extracted document text.</p>}
                </blockquote>
              ))}
            </div>
          </details>
        )}
        {!isUser && message.status === "complete" && <button type="button" className="message-copy" onClick={() => navigator.clipboard?.writeText(message.content)}><Icon name="copy" size={14} /> Copy</button>}
      </div>
      {isUser && <span className="chat-message-avatar chat-message-avatar--user" aria-hidden="true">You</span>}
    </article>
  );
}

function AIChat() {
  const [, setParams] = useSearchParams();
  const providerSelection = useLLMProvider();
  const [documents, setDocuments] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [conversation, setConversation] = useState(null);
  const [messages, setMessages] = useState([]);
  const [selectedNames, setSelectedNames] = useState([]);
  const [question, setQuestion] = useState("");
  const [conversationSearch, setConversationSearch] = useState("");
  const [loadingWorkspace, setLoadingWorkspace] = useState(true);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [hasOlder, setHasOlder] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retrying, setRetrying] = useState("");
  const [error, setError] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const [documentPickerOpen, setDocumentPickerOpen] = useState(false);
  const [maxDocuments, setMaxDocuments] = useState(10);
  const threadEndRef = useRef(null);
  const bootstrapRef = useRef(null);
  const localMessageCounterRef = useRef(0);

  // Modal state
  const [renameModal, setRenameModal] = useState({ open: false, item: null });
  const [deleteModal, setDeleteModal] = useState({ open: false, item: null });

  const groups = useMemo(() => groupedConversations(conversations, conversationSearch), [conversations, conversationSearch]);
  const selectedDocuments = useMemo(() => selectedNames.map((name) => documents.find((item) => item.name === name)).filter(Boolean), [documents, selectedNames]);

  useEffect(() => {
    let active = true;
    if (!bootstrapRef.current) {
      bootstrapRef.current = (async () => {
        const items = await api.documents();
        const history = await api.conversations();
        const currentParams = new URLSearchParams(window.location.search);
        const requestedConversation = currentParams.get("conversation");
        const requestedDocument = currentParams.get("document");
        let selected;
        let activeData;
        if (requestedConversation) {
          activeData = await api.getConversation(requestedConversation);
          selected = history.find((item) => String(item.id) === String(requestedConversation)) || activeData.conversation;
        } else if (requestedDocument && items.some((item) => item.name === requestedDocument && item.indexed)) {
          const created = await api.createConversation({ document_names: [requestedDocument] });
          selected = created.conversation;
          activeData = await api.getConversation(selected.id);
          history.unshift(selected);
        } else if (history.length) {
          selected = history[0];
          activeData = await api.getConversation(selected.id);
        } else {
          const created = await api.createConversation({ document_names: [] });
          selected = created.conversation;
          activeData = await api.getConversation(selected.id);
          history.push(selected);
        }
        return { items, history, selected, activeData };
      })();
    }
    bootstrapRef.current.then((state) => {
      if (!active) return;
      setDocuments(state.items);
      setConversations(state.history);
      setConversation(state.activeData.conversation);
      setSelectedNames(state.activeData.conversation.document_names || []);
      setMessages(state.activeData.messages || []);
      setHasOlder(state.activeData.has_more);
      setMaxDocuments(Number(import.meta.env.VITE_MAX_CHAT_DOCUMENTS || 10));
      setLoadingWorkspace(false);
      setParams({ conversation: String(state.activeData.conversation.id) }, { replace: true });
    }).catch((err) => {
      if (active) { setError(err.message); setLoadingWorkspace(false); }
    });
    return () => { active = false; };
  }, [setParams]);

  useEffect(() => { threadEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages]);

  const refreshConversationList = useCallback(async () => {
    const items = await api.conversations();
    setConversations(items);
    return items;
  }, []);

  const loadConversation = async (id) => {
    if (busy || String(conversation?.id) === String(id)) return;
    setLoadingConversation(true);
    setError("");
    try {
      const data = await api.getConversation(id);
      setConversation(data.conversation);
      setSelectedNames(data.conversation.document_names || []);
      setMessages(data.messages || []);
      setHasOlder(data.has_more);
      setParams({ conversation: String(id) }, { replace: true });
    } catch (err) { setError(err.message); }
    finally { setLoadingConversation(false); }
  };

  const newChat = async () => {
    if (busy) return;
    setError("");
    try {
      const data = await api.createConversation({ document_names: [] });
      setConversation(data.conversation);
      setSelectedNames([]);
      setMessages([]);
      setHasOlder(false);
      setConversations((items) => [data.conversation, ...items]);
      setParams({ conversation: String(data.conversation.id) }, { replace: true });
      setQuestion("");
    } catch (err) { setError(err.message); }
  };

  const toggleDocument = async (name) => {
    if (!conversation || busy) return;
    const next = selectedNames.includes(name) ? selectedNames.filter((item) => item !== name) : [...selectedNames, name];
    if (next.length > maxDocuments) { setError(`Select no more than ${maxDocuments} documents.`); return; }
    const previous = selectedNames;
    setSelectedNames(next);
    setError("");
    try {
      const data = await api.updateConversation(conversation.id, { document_names: next });
      setConversation(data.conversation);
      setConversations((items) => items.map((item) => item.id === data.conversation.id ? data.conversation : item));
    } catch (err) { setSelectedNames(previous); setError(err.message); }
  };

  const sendPrompt = async (rawPrompt = question, action = null) => {
    const content = rawPrompt.trim();
    if (!content || busy || !conversation) return;
    if (!providerSelection.selectedProvider || !providerSelection.canUseSelectedProvider) {
      setError(providerSelection.error || providerSelection.selectedProviderInfo?.reason || "Wait for provider settings to load, then choose an available provider.");
      return;
    }
    if (!selectedNames.length) {
      setDocumentPickerOpen(true);
      setError("Select at least one indexed document before starting a document conversation.");
      return;
    }
    if (action && selectedNames.length !== 1) {
      setDocumentPickerOpen(true);
      setError("Select exactly one document for a summary or key-point extraction.");
      return;
    }
    setError("");
    setBusy(true);
    localMessageCounterRef.current += 1;
    const stamp = localMessageCounterRef.current;
    const localUserId = `local-user-${stamp}`;
    const localAssistantId = `local-assistant-${stamp}`;
    setMessages((items) => [...items,
      { id: localUserId, role: "user", content, status: "complete", action, sources: [] },
      { id: localAssistantId, role: "assistant", content: "", status: "pending", action, sources: [], provider: providerSelection.selectedProvider },
    ]);
    try {
      const data = await api.sendConversationMessage(conversation.id, { content, action, provider: providerSelection.selectedProvider });
      setMessages((items) => [...items.filter((item) => item.id !== localUserId && item.id !== localAssistantId), data.user_message, data.assistant_message]);
      setConversation(data.conversation);
      setConversations((items) => [data.conversation, ...items.filter((item) => item.id !== data.conversation.id)]);
      if (rawPrompt === question) setQuestion("");
    } catch (err) {
      if (err.data?.assistant_message_id) {
        try {
          const latest = await api.getConversation(conversation.id);
          setMessages(latest.messages || []);
          setHasOlder(latest.has_more);
          setConversation(latest.conversation);
          await refreshConversationList();
        } catch { setMessages((items) => items.filter((item) => item.id !== localAssistantId)); }
      } else {
        setMessages((items) => items.filter((item) => item.id !== localUserId && item.id !== localAssistantId));
      }
      setError(err.message);
    } finally { setBusy(false); }
  };

  const retryResponse = async (messageId) => {
    if (busy) return;
    setRetrying(String(messageId));
    setError("");
    try {
      const data = await api.retryConversationMessage(conversation.id, messageId);
      setConversation(data.conversation);
      setMessages((items) => items.map((item) => item.id === data.assistant_message.id ? data.assistant_message : item));
      await refreshConversationList();
    } catch (err) {
      setError(err.message);
      try {
        const latest = await api.getConversation(conversation.id);
        setMessages(latest.messages || []);
      } catch { /* Keep the failed message visible for another attempt. */ }
    } finally { setRetrying(""); }
  };

  const renameConversation = (item) => {
    setRenameModal({ open: true, item });
  };

  const handleRenameConfirm = async (newTitle) => {
    const item = renameModal.item;
    setRenameModal({ open: false, item: null });
    if (!item || !newTitle) return;
    try {
      const data = await api.updateConversation(item.id, { title: newTitle });
      setConversations((items) => items.map((entry) => entry.id === item.id ? data.conversation : entry));
      if (conversation?.id === item.id) setConversation(data.conversation);
    } catch (err) { setError(err.message); }
  };

  const removeConversation = (item) => {
    setDeleteModal({ open: true, item });
  };

  const handleDeleteConfirm = async () => {
    const item = deleteModal.item;
    setDeleteModal({ open: false, item: null });
    if (!item) return;
    try {
      await api.deleteConversation(item.id);
      const items = conversations.filter((entry) => entry.id !== item.id);
      setConversations(items);
      if (conversation?.id === item.id) {
        if (items.length) await loadConversation(items[0].id);
        else {
          const created = await api.createConversation({ document_names: [] });
          setConversation(created.conversation);
          setSelectedNames([]);
          setMessages([]);
          setConversations([created.conversation]);
          setParams({ conversation: String(created.conversation.id) }, { replace: true });
        }
      }
    } catch (err) { setError(err.message); }
  };
  const loadOlderMessages = async () => {
    if (!conversation || !hasOlder || loadingOlder || !messages.length) return;
    setLoadingOlder(true);
    try {
      const older = await api.getConversation(conversation.id, { beforeId: messages[0].id, limit: 100 });
      setMessages((items) => [...older.messages, ...items]);
      setHasOlder(older.has_more);
    } catch (err) { setError(err.message); }
    finally { setLoadingOlder(false); }
  };

  const runStarter = (starter) => {
    if (selectedNames.length < (starter.needs || 1)) {
      setDocumentPickerOpen(true);
      setError(starter.action ? "Select one indexed document first." : "Select at least two indexed documents for a comparison.");
      return;
    }
    if (starter.action && selectedNames.length !== 1) {
      setDocumentPickerOpen(true);
      setError("Choose exactly one document for this action.");
      return;
    }
    sendPrompt(starter.prompt, starter.action);
  };

  return (
    <AppLayout title="AI document chat" subtitle="A private workspace for understanding your documents.">
      {error && <div className="alert alert--error chat-page-alert" role="alert"><Icon name="warning" /><span>{error}</span><button type="button" onClick={() => setError("")} aria-label="Dismiss error"><Icon name="close" size={16} /></button></div>}
      <section className={`chat-product${collapsed ? " chat-product--collapsed" : ""}`} aria-label="DocuMind conversations">
        <aside className="conversation-rail" aria-label="Saved conversations">
          <div className="conversation-rail-heading"><div><span className="section-kicker">DOCUMIND</span><h2>Chats</h2></div><button type="button" className="icon-button" onClick={() => setCollapsed(true)} aria-label="Collapse conversation sidebar" title="Collapse sidebar"><Icon name="close" size={17} /></button></div>
          <Button variant="primary" className="conversation-new-button" icon={<Icon name="plus" size={17} />} onClick={newChat} disabled={busy}>New chat</Button>
          <label className="conversation-search"><Icon name="search" size={16} /><span className="sr-only">Search conversations</span><input value={conversationSearch} onChange={(event) => setConversationSearch(event.target.value)} placeholder="Search conversations" /></label>
          <div className="conversation-list" aria-live="polite">
            {loadingWorkspace ? <div className="conversation-list-note" role="status">Loading saved chats…</div> : groups.length ? groups.map(([group, items]) => (
              <section className="conversation-group" key={group}>
                <h3>{group}</h3>
                {items.map((item) => (
                  <div className={`conversation-list-item${conversation?.id === item.id ? " conversation-list-item--active" : ""}`} key={item.id}>
                    <button type="button" className="conversation-open" onClick={() => loadConversation(item.id)} title={item.title} disabled={busy || loadingConversation}><span>{item.title}</span><small>{(item.document_names || []).length ? `${item.document_names.length} document${item.document_names.length === 1 ? "" : "s"}` : "No documents selected"}</small></button>
                    <div className="conversation-item-actions"><button type="button" aria-label={`Rename ${item.title}`} title="Rename" onClick={() => renameConversation(item)} disabled={busy}><Icon name="more" size={16} /></button><button type="button" aria-label={`Delete ${item.title}`} title="Delete" onClick={() => removeConversation(item)} disabled={busy}><Icon name="trash" size={15} /></button></div>
                  </div>
                ))}
              </section>
            )) : <p className="conversation-list-note">No saved conversations yet.</p>}
          </div>
          <div className="conversation-rail-foot"><span className="privacy-dot" />Your conversations are private to your account.</div>
        </aside>

        <div className="chat-main-panel">
          <header className="conversation-topbar">
            <div className="conversation-title-wrap">
              {collapsed && <button type="button" className="icon-button" onClick={() => setCollapsed(false)} aria-label="Expand conversation sidebar"><Icon name="menu" size={18} /></button>}
              <div><span className="section-kicker">CURRENT CONVERSATION</span><h2 title={conversation?.title || "New chat"}>{conversation?.title || "New chat"}</h2></div>
            </div>
            <div className="chat-provider-controls">
              <LLMProviderSelector selection={providerSelection} id="chat-provider" disabled={busy || Boolean(retrying)} />
              <span className="conversation-private"><span className="privacy-dot" />Private</span>
            </div>
          </header>

          <div className="chat-document-context">
            <div className="chat-document-context-title"><span className="context-icon"><Icon name="documents" size={17} /></span><div><strong>Document context</strong><small>{selectedNames.length ? `${selectedNames.length} selected · only these files are searched` : "Select files to ground this chat"}</small></div></div>
            <details className="document-picker" open={documentPickerOpen} onToggle={(event) => setDocumentPickerOpen(event.currentTarget.open)}>
              <summary><Icon name="plus" size={15} /> Add documents</summary>
              <div className="document-picker-panel">
                <strong>Choose indexed documents</strong>
                <p>Select up to {maxDocuments}. Search is limited to the selected files.</p>
                {documents.filter((item) => item.indexed).length ? documents.map((item) => (
                  <label className={`document-picker-option${item.indexed ? "" : " document-picker-option--disabled"}`} key={item.name}>
                    <input type="checkbox" checked={selectedNames.includes(item.name)} disabled={!item.indexed || busy || !conversation} onChange={() => toggleDocument(item.name)} />
                    <span><strong>{item.name}</strong><small>{item.indexed ? "Ready for search" : "Index unavailable"}</small></span>
                  </label>
                )) : <p className="document-picker-empty">No indexed documents are available. Upload a PDF, DOCX, or TXT file first.</p>}
                <button className="document-picker-done" type="button" onClick={() => setDocumentPickerOpen(false)}>Done</button>
              </div>
            </details>
            <div className="selected-document-chips">
              {selectedDocuments.map((item) => <span className="selected-document-chip" key={item.name}><Icon name="file" size={13} />{item.name}<button type="button" aria-label={`Remove ${item.name}`} onClick={() => toggleDocument(item.name)} disabled={busy}><Icon name="close" size={13} /></button></span>)}
            </div>
          </div>

          <div className="chat-thread chat-thread--light" aria-live="polite">
            {loadingConversation && <div className="chat-thread-status" role="status">Loading conversation…</div>}
            {hasOlder && messages.length > 0 && <button type="button" className="load-older-messages" onClick={loadOlderMessages} disabled={loadingOlder}>{loadingOlder ? "Loading…" : "Load older messages"}</button>}
            {!messages.length && !loadingWorkspace && !loadingConversation && (
              <div className="chat-intro chat-intro--light">
                <span className="chat-intro-icon"><Icon name="sparkles" size={22} /></span>
                <span className="chat-intro-label">DOCUMENT ASSISTANT</span>
                <h2>What can I help you understand?</h2>
                <p>Ask questions, summarize documents, compare research papers, or extract key insights from your files.</p>
                <div className="chat-action-grid">
                  {starterActions.map((starter) => <button type="button" key={starter.label} onClick={() => runStarter(starter)} disabled={busy || !providerSelection.canUseSelectedProvider}><Icon name={starter.icon} size={17} /><span>{starter.label}</span><Icon name="arrow" size={14} /></button>)}
                </div>
                {!documents.length && <Link className="chat-upload-link" to="/upload">Upload a document to begin <Icon name="arrow" size={14} /></Link>}
              </div>
            )}
            {messages.map((message) => <ChatMessage key={message.id} message={message} onRetry={retryResponse} retrying={retrying} />)}
            <div ref={threadEndRef} />
          </div>

          <form className="chat-composer chat-composer--light" onSubmit={(event) => { event.preventDefault(); sendPrompt(); }}>
            <label className="sr-only" htmlFor="chat-question">Message DocuMind about your selected documents</label>
            <textarea id="chat-question" rows="1" value={question} onChange={(event) => setQuestion(event.target.value)} placeholder={selectedNames.length ? "Message DocuMind about your selected documents…" : "Select a document to start a grounded conversation…"} disabled={busy || !conversation} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
            <div className="composer-footer composer-footer--light"><span>{selectedNames.length ? `Searching ${selectedNames.length} selected document${selectedNames.length === 1 ? "" : "s"}` : "Choose document context above to enable grounded answers"}<i /> Enter to send · Shift+Enter for a new line</span><Button type="submit" variant="primary" size="sm" icon={<Icon name="send" size={15} />} disabled={!question.trim() || !selectedNames.length || busy || !conversation || !providerSelection.canUseSelectedProvider} loading={busy}>Send</Button></div>
          </form>
          <p className="chat-grounding-note">DocuMind answers are grounded in retrieved passages. Review source excerpts and verify important details.</p>
        </div>
      </section>
      <ConfirmModal
        open={deleteModal.open}
        title="Delete conversation"
        message={deleteModal.item ? `Delete "${deleteModal.item.title}" and all its saved messages? This cannot be undone.` : ''}
        confirmLabel="Delete"
        onConfirm={handleDeleteConfirm}
        onCancel={() => setDeleteModal({ open: false, item: null })}
      />
      <PromptModal
        open={renameModal.open}
        title="Rename conversation"
        label="New title"
        initialValue={renameModal.item?.title ?? ''}
        placeholder="Enter a conversation title"
        confirmLabel="Rename"
        onConfirm={handleRenameConfirm}
        onCancel={() => setRenameModal({ open: false, item: null })}
      />
    </AppLayout>
  );
}

export default AIChat;

\n