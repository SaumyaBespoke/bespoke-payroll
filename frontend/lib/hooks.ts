import { useState } from "react";
import {
  useQuery as useTanStackQuery,
  useQueryClient,
} from "@tanstack/react-query";

export function useQuery<T>(
  load: () => Promise<T>,
  deps: unknown[],
  namespace: string,
  poll?: (data: T | undefined) => number | false,
  enabled = true,
  staleTime?: number,
) {
  const client = useQueryClient();
  const queryKey = ["payroll", namespace, ...deps];
  const result = useTanStackQuery({ queryKey, queryFn: load, enabled, ...(staleTime === undefined ? {} : { staleTime }), refetchInterval: poll ? (query) => poll(query.state.data) : false });
  return {
    data: result.data,
    loading: result.isPending,
    error: result.error instanceof Error ? result.error.message : "",
    refreshing: result.isFetching && !result.isPending,
    refresh: (cancelRefetch = false) => {
      return client.invalidateQueries(
        { queryKey, exact: true },
        { cancelRefetch },
      );
    },
  };
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  async function run(action: () => Promise<unknown>, success?: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
      if (success) setMessage(success);
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
      return false;
    } finally {
      setBusy(false);
    }
  }
  function clear() {
    setError("");
    setMessage("");
  }
  return { busy, error, message, run, clear };
}
