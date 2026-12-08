import { useEffect, useState } from "react";
import { api } from "../lib/api";

export function useLLMProvider() {
  const [providers, setProviders] = useState([]);
  const [selectedProvider, setSelectedProvider] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api
      .providers()
      .then((data) => {
        if (!active) return;
        const list = Array.isArray(data.providers) ? data.providers : [];
        setProviders(list);
        const defaultId = data.default_provider;
        const initial = list.find((p) => p.id === defaultId && p.available)
          || list.find((p) => p.available)
          || list[0];
        if (initial) {
          setSelectedProvider(initial.id);
        }
      })
      .catch((err) => {
        if (active) setError(err.message || "Failed to load AI providers");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const selectedProviderInfo = providers.find((p) => p.id === selectedProvider) || null;
  const canUseSelectedProvider = Boolean(selectedProviderInfo?.available);

  return {
    providers,
    selectedProvider,
    selectedProviderInfo,
    selectProvider: setSelectedProvider,
    canUseSelectedProvider,
    loading,
    error,
  };
}
