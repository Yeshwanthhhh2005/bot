import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";

interface QueryBalance {
  remaining: number;
  purchased: number;
  used: number;
  current_bundle?: number;
  // Admin overrides + pay-as-you-go (from /api/billing/balance)
  is_unlimited?: boolean;
  custom_plan?: boolean;
  custom_note?: string | null;
  payg_enabled?: boolean;
  payg_balance_paise?: number;
  payg_rate_paise_per_query?: number;
  payg_queries_used?: number;
  payg_charged_paise?: number;
}

interface PlanFeatures {
  streaming: boolean;
  handoff: boolean;
  export: boolean;
  remove_branding: boolean;
  url_scraping: boolean;
  agentic: boolean;
  custom_css?: boolean;
  max_file_size_mb: number;
  max_scrape_pages: number;
  rate_limit_per_min: number;
  themes: string;
  support: string;
  api_keys?: number;
}

export interface BillingUsageResponse {
  plan: string;
  plan_name: string;
  status: string;
  queries: QueryBalance;
  // Backwards-compat shape kept by /api/billing/usage so older consumers keep
  // working — new code should read .queries directly.
  usage: {
    queries: {
      used: number;
      limit: number;
      remaining: number;
      percent: number;
    };
  };
  features: PlanFeatures;
}

export function usePlan() {
  const { token } = useAuth();

  const { data, isLoading } = useQuery<BillingUsageResponse>({
    queryKey: ["/api/billing/usage"],
    enabled: !!token,
    staleTime: 30_000,
    queryFn: async () => {
      const res = await fetch("/api/billing/usage", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("Failed to load plan info");
      return res.json();
    },
  });

  const canUse = (feature: string): boolean => {
    if (!data) return false;
    const features = data.features as Record<string, unknown>;
    if (feature in features) {
      const val = features[feature];
      if (typeof val === "boolean") return val;
      if (typeof val === "number") return val > 0;
    }
    return false;
  };

  return {
    plan: data?.plan ?? null,
    planName: data?.plan_name ?? null,
    queries: data?.queries ?? null,
    // Backwards-compat usage block; needed for the Plan & Usage card which
    // shows used / limit / percent in one shot without recomputing.
    usage: data?.usage ?? null,
    features: data?.features ?? null,
    isLoading,
    canUse,
  };
}

/**
 * Lightweight balance hook used by the chat-input counter. Pulls from
 * /api/billing/balance (small payload, 10s stale) instead of the heavier
 * /usage endpoint so the counter feels live.
 *
 * Returns a refresh() helper for components that want to force a refetch
 * (e.g. immediately after a purchase webhook fires).
 */
export function useQueryBalance() {
  const { token } = useAuth();
  const qc = useQueryClient();

  const { data, isLoading } = useQuery<QueryBalance>({
    queryKey: ["/api/billing/balance"],
    enabled: !!token,
    staleTime: 10_000,
    refetchOnWindowFocus: true,
    queryFn: async () => {
      const res = await fetch("/api/billing/balance", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("Failed to load balance");
      return res.json();
    },
  });

  return {
    balance: data ?? null,
    isLoading,
    refresh: () => {
      qc.invalidateQueries({ queryKey: ["/api/billing/balance"] });
      qc.invalidateQueries({ queryKey: ["/api/billing/usage"] });
    },
  };
}
