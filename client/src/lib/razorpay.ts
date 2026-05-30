/**
 * Razorpay checkout.js loader + helpers.
 *
 * Razorpay is the live (INR-only) gateway. Its modal handles UPI
 * (PhonePe/GPay/etc.), cards, netbanking and wallets. We load the script
 * lazily on first use so it isn't in the critical path for users who never
 * open the pricing page.
 */

const SCRIPT_SRC = "https://checkout.razorpay.com/v1/checkout.js";

declare global {
  interface Window {
    Razorpay?: new (options: RazorpayOptions) => { open: () => void };
  }
}

let loadPromise: Promise<boolean> | null = null;

/** Inject checkout.js once; resolves true when window.Razorpay is ready. */
export function loadRazorpay(): Promise<boolean> {
  if (window.Razorpay) return Promise.resolve(true);
  if (loadPromise) return loadPromise;
  loadPromise = new Promise<boolean>((resolve) => {
    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${SCRIPT_SRC}"]`,
    );
    if (existing) {
      existing.addEventListener("load", () => resolve(!!window.Razorpay));
      existing.addEventListener("error", () => resolve(false));
      if (window.Razorpay) resolve(true);
      return;
    }
    const script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve(!!window.Razorpay);
    script.onerror = () => {
      loadPromise = null; // allow a retry on next attempt
      resolve(false);
    };
    document.body.appendChild(script);
  });
  return loadPromise;
}

export interface RazorpayHandlerResponse {
  razorpay_payment_id: string;
  razorpay_order_id?: string;
  razorpay_subscription_id?: string;
  razorpay_signature: string;
}

export interface RazorpayOptions {
  key: string;
  name: string;
  description?: string;
  image?: string;
  // Exactly one of order_id / subscription_id is set.
  order_id?: string;
  subscription_id?: string;
  amount?: number;       // paise (display only for subscriptions)
  currency?: string;
  prefill?: { email?: string; contact?: string; name?: string };
  notes?: Record<string, string>;
  theme?: { color?: string };
  handler?: (response: RazorpayHandlerResponse) => void;
  modal?: { ondismiss?: () => void };
}

/**
 * Open the Razorpay checkout modal. Resolves with the handler response on a
 * successful payment, or null if the user dismisses the modal.
 */
export async function openRazorpayCheckout(
  options: Omit<RazorpayOptions, "handler" | "modal">,
): Promise<RazorpayHandlerResponse | null> {
  const ok = await loadRazorpay();
  if (!ok || !window.Razorpay) {
    throw new Error("Could not load Razorpay checkout. Check your connection and retry.");
  }
  return new Promise<RazorpayHandlerResponse | null>((resolve) => {
    let settled = false;
    const rzp = new window.Razorpay!({
      ...options,
      handler: (response) => {
        settled = true;
        resolve(response);
      },
      modal: {
        ondismiss: () => {
          if (!settled) resolve(null);
        },
      },
    });
    rzp.open();
  });
}
