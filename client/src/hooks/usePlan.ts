import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";

interface UsageItem {
  used: number;
  limit: number;
  percent: number;
}

interface PlanUsage {
  queries: UsageItem;
  documents: UsageItem;
  projects: UsageItem;
  api_keys: UsageItem;
}

interface PlanFeatures {
  streaming: boolean;
  handoff: boolean;
  export: boolean;
  remove_branding: boolean;
  url_scraping: boolean;
  agentic: boolean;
  max_file_size_mb: number;
  max_scrape_pages: number;
  rate_limit_per_min: number;
  themes: string;
  support: string;
}

interface BillingUsageResponse {
  plan: string;
  plan_name: string;
  usage: PlanUsage;
  features: PlanFeatures;
}

export function usePlan() {
  const { token } = useAuth();

  const { data, isLoading } = useQuery<BillingUsageResponse>({
    queryKey: ["/api/billing/usage"],
    enabled: !!token,
    staleTime: 60_000,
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
    if (feature in (data.features as Record<string, unknown>)) {
      const val = data.features[feature as keyof PlanFeatures];
      if (typeof val === "boolean") return val;
      if (typeof val === "number") return val > 0;
    }
    if (feature in (data.usage as Record<string, unknown>)) {
      const item = data.usage[feature as keyof PlanUsage];
      return item.limit > 0;
    }
    return false;
  };

  return {
    plan: data?.plan ?? null,
    planName: data?.plan_name ?? null,
    usage: data?.usage ?? null,
    features: data?.features ?? null,
    isLoading,
    canUse,
  };
}
