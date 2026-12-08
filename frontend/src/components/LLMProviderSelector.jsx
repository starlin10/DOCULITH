function LLMProviderSelector({ selection, id, disabled = false }) {
  const {
    providers,
    selectedProvider,
    selectedProviderInfo,
    selectProvider,
    loading,
    error,
  } = selection;
  const controlId = id || "llm-provider";

  return (
    <div className="provider-selector">
      <div className="provider-selector-heading">
        <label htmlFor={controlId}>AI provider</label>
        {selectedProviderInfo && (
          <span className={`provider-selector-state${selectedProviderInfo.available ? "" : " provider-selector-state--unavailable"}`}>
            {selectedProviderInfo.available ? "Configured" : "Unavailable"}
          </span>
        )}
      </div>
      <select
        id={controlId}
        className="form-select provider-selector-select"
        value={selectedProvider || ""}
        onChange={(event) => selectProvider(event.target.value)}
        disabled={disabled || loading || providers.length === 0}
        aria-describedby={`${controlId}-status`}
      >
        {!selectedProvider && <option value="">{loading ? "Loading providers…" : "Provider unavailable"}</option>}
        {providers.map((provider) => (
          <option key={provider.id} value={provider.id} disabled={!provider.available}>
            {provider.display_name}{provider.available ? "" : " — unavailable"}
          </option>
        ))}
      </select>
      <small id={`${controlId}-status`} className={error || selectedProviderInfo?.reason ? "provider-selector-help provider-selector-help--error" : "provider-selector-help"} role={error ? "alert" : undefined}>
        {error || selectedProviderInfo?.reason || "Used for your next AI request."}
      </small>
    </div>
  );
}

export default LLMProviderSelector;
