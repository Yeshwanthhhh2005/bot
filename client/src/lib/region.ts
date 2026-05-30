/**
 * Geographical billing region — detected server-side from the request IP
 * and cached in sessionStorage for the lifetime of the tab.
 *
 * Why session-scoped, not in-memory: a page navigation (Pricing → Dashboard
 * → Checkout) must see the same currency the user saw at the moment they
 * picked a plan. Re-detecting mid-flow is what causes the "the page said
 * ₹2,075 but Stripe charged $25" complaint.
 */
import { useEffect, useState } from "react";

export interface DetectedRegion {
  country: string | null;       // ISO 3166-1 alpha-2, or null when unresolved
  currency: string;             // lowercase ISO 4217 — matches transactions.currency
  currency_symbol: string;
  gateway: "razorpay" | "stripe" | "phonepe";
  supports_upi: boolean;
  detected_from: "header" | "ip";
}

const SESSION_KEY = "botgpt.region";

// Razorpay is INR-only and the sole live gateway, so ₹ is the default even
// when IP/timezone detection fails — it matches what checkout will charge.
const FALLBACK: DetectedRegion = {
  country: null,
  currency: "inr",
  currency_symbol: "₹",
  gateway: "razorpay",
  supports_upi: true,
  detected_from: "ip",
};

// Currency catalog mirror of server/currency.py — only the fields the UI needs.
// While Razorpay is the only gateway everything routes to it in INR; the other
// currencies are kept for when Stripe (USD/global) is re-enabled.
const CURRENCY_BY_CODE: Record<string, { code: string; symbol: string; gateway: "razorpay" | "stripe" | "phonepe" }> = {
  inr: { code: "inr", symbol: "₹", gateway: "razorpay" },
  usd: { code: "usd", symbol: "$", gateway: "stripe" },
  eur: { code: "eur", symbol: "€", gateway: "stripe" },
  gbp: { code: "gbp", symbol: "£", gateway: "stripe" },
  aed: { code: "aed", symbol: "د.إ", gateway: "stripe" },
  sgd: { code: "sgd", symbol: "S$", gateway: "stripe" },
  aud: { code: "aud", symbol: "A$", gateway: "stripe" },
  cad: { code: "cad", symbol: "C$", gateway: "stripe" },
};

// Eurozone short-list (matches server/currency.py _COUNTRY_TO_CURRENCY).
const EUROZONE = new Set([
  "AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR",
  "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PT", "SI", "SK",
]);

// IANA timezone prefix → ISO country. Only the entries the currency map cares
// about — anything else falls through to USD. Deliberately short; this is a
// fallback for the localhost/dev case, not a primary detection path.
function countryFromTimezone(tz: string): string | null {
  if (!tz) return null;
  // India / Sri Lanka share the timezone; both map to INR for our purposes.
  if (tz === "Asia/Kolkata" || tz === "Asia/Calcutta" || tz === "Asia/Colombo") return "IN";
  if (tz === "Europe/London") return "GB";
  if (tz === "Asia/Dubai") return "AE";
  if (tz === "Asia/Singapore") return "SG";
  if (tz.startsWith("Australia/")) return "AU";
  if (tz.startsWith("America/Toronto") || tz.startsWith("America/Vancouver")
   || tz.startsWith("America/Montreal") || tz.startsWith("America/Edmonton")
   || tz.startsWith("America/Halifax") || tz.startsWith("America/Winnipeg")) return "CA";
  if (tz.startsWith("Europe/")) {
    // Mostly eurozone; coarse mapping is fine — we only care about currency.
    const city = tz.split("/")[1] || "";
    const cityToCountry: Record<string, string> = {
      Berlin: "DE", Paris: "FR", Madrid: "ES", Rome: "IT", Amsterdam: "NL",
      Dublin: "IE", Lisbon: "PT", Athens: "GR", Helsinki: "FI", Vienna: "AT",
      Brussels: "BE", Luxembourg: "LU", Riga: "LV", Tallinn: "EE", Vilnius: "LT",
      Bratislava: "SK", Ljubljana: "SI", Malta: "MT", Nicosia: "CY", Zagreb: "HR",
    };
    return cityToCountry[city] ?? null;
  }
  if (tz.startsWith("America/")) return "US";
  return null;
}

function regionFromCountry(country: string): DetectedRegion {
  let currencyCode: string;
  if (country === "IN") currencyCode = "inr";
  else if (country === "US") currencyCode = "usd";
  else if (EUROZONE.has(country)) currencyCode = "eur";
  else if (country === "GB") currencyCode = "gbp";
  else if (country === "AE") currencyCode = "aed";
  else if (country === "SG") currencyCode = "sgd";
  else if (country === "AU") currencyCode = "aud";
  else if (country === "CA") currencyCode = "cad";
  else currencyCode = "usd";
  const info = CURRENCY_BY_CODE[currencyCode] ?? CURRENCY_BY_CODE.usd;
  return {
    country,
    currency: info.code,
    currency_symbol: info.symbol,
    gateway: info.gateway,
    supports_upi: info.gateway === "phonepe" || info.gateway === "razorpay",
    detected_from: "ip",
  };
}

/** Browser fallback used only when the server couldn't resolve a country
 *  (typically: running on localhost in dev, no CDN headers, no public IP).
 *  Returns null when no useful hint is available so callers can stick with
 *  the USD default. */
function detectFromBrowser(): DetectedRegion | null {
  if (typeof Intl === "undefined") return null;
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    const country = countryFromTimezone(tz);
    if (country) return regionFromCountry(country);
  } catch {}
  return null;
}

let inflight: Promise<DetectedRegion> | null = null;

function readCache(): DetectedRegion | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as DetectedRegion;
    if (parsed && typeof parsed.currency === "string") return parsed;
  } catch {}
  return null;
}

function writeCache(region: DetectedRegion): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(region));
  } catch {}
}

export async function detectRegion(): Promise<DetectedRegion> {
  const cached = readCache();
  if (cached) return cached;
  if (inflight) return inflight;

  inflight = (async () => {
    try {
      const res = await fetch("/api/billing/region");
      if (!res.ok) throw new Error(`status ${res.status}`);
      const data = (await res.json()) as DetectedRegion;
      // Server returns country=null when it can't resolve the IP — typically
      // localhost dev (loopback rejected by _client_ip) or sandboxed test
      // envs without a CDN header. Fall back to the browser's timezone hint
      // so dev shows the same currency the user will see in production.
      if (!data.country) {
        const fromBrowser = detectFromBrowser();
        if (fromBrowser) {
          writeCache(fromBrowser);
          return fromBrowser;
        }
      }
      writeCache(data);
      return data;
    } catch {
      // Don't poison the cache on failure — let the next call retry.
      // Still try the browser hint so the user isn't stuck on USD if their
      // network blocks the API call.
      return detectFromBrowser() ?? FALLBACK;
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

/** React hook variant — returns the region as it resolves. */
export function useDetectedRegion(): {
  region: DetectedRegion;
  loading: boolean;
} {
  const initial = readCache();
  const [region, setRegion] = useState<DetectedRegion>(initial ?? FALLBACK);
  const [loading, setLoading] = useState<boolean>(!initial);

  useEffect(() => {
    let cancelled = false;
    if (initial) return;
    detectRegion()
      .then((r) => {
        if (!cancelled) setRegion(r);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { region, loading };
}
