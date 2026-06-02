import { Link } from "wouter";
import { ArrowRight } from "lucide-react";
import { ThemeToggle } from "@/components/theme-toggle";

type Doc = "terms" | "privacy" | "refund";

const UPDATED = "June 2026";

const CONTENT: Record<Doc, { title: string; sections: { h: string; p: string }[] }> = {
  terms: {
    title: "Terms of Service",
    sections: [
      { h: "1. Acceptance", p: "By creating a BotPlexus account or using the service, you agree to these Terms of Service and our Privacy Policy. If you do not agree, do not use the service." },
      { h: "2. The service", p: "BotPlexus lets you build AI chatbots (FAQ and agentic) from your own content and embed them on your website and channels. You are responsible for the content you upload and for how your bots respond to your users." },
      { h: "3. Accounts", p: "You must provide accurate signup information, keep your credentials secure, and are responsible for activity under your account. You must be able to form a binding contract to use the service." },
      { h: "4. Acceptable use", p: "Do not use BotPlexus for unlawful, harmful, infringing, or abusive purposes, to send spam, or to upload content you do not have the rights to. We may suspend accounts that violate these terms." },
      { h: "5. Plans & billing", p: "Paid plans are billed monthly in INR via Razorpay and renew until cancelled. You can cancel anytime to stop future charges and keep access until the end of the current cycle. Your query quota resets each billing cycle. Pay-as-you-go is a prepaid wallet charged per query. All payments are non-refundable; see the Refund Policy." },
      { h: "6. Availability & changes", p: "We work to keep the service available but provide it on an as-is basis without warranties. We may update features and these terms; continued use after changes means you accept them." },
      { h: "7. Contact", p: "Questions about these terms? Contact us through the support options in your dashboard." },
    ],
  },
  privacy: {
    title: "Privacy Policy",
    sections: [
      { h: "1. What we collect", p: "Account details (name, business name, email), the documents and content you upload to train your bots, conversation data from your bots, and usage/billing information." },
      { h: "2. How we use it", p: "To provide and operate the service: authenticate you, generate bot responses from your content, show analytics, process payments, and improve reliability and support." },
      { h: "3. Sub-processors", p: "We use trusted providers to run the service, including Supabase (authentication), Neon (database), OpenAI (AI responses), and Razorpay (payments). Your data is shared with them only to deliver the service." },
      { h: "4. Data retention & control", p: "Your content is retained while your account is active. You can delete documents, projects, or your account at any time; deleting removes the associated data." },
      { h: "5. Security", p: "We use industry-standard measures including encryption in transit, scoped access tokens, and per-tenant isolation. No method is 100% secure, but we take protection seriously." },
      { h: "6. Your rights", p: "You may request access to, correction of, or deletion of your personal data via the support options in your dashboard." },
    ],
  },
  refund: {
    title: "Refund Policy",
    sections: [
      { h: "No refunds", p: "All payments to BotPlexus are final and non-refundable. This includes monthly subscriptions, top-ups, and pay-as-you-go wallet credits. Please review your plan carefully before purchasing." },
      { h: "Cancel anytime", p: "You can cancel your subscription at any time from your dashboard. Cancelling stops all future charges and you keep access until the end of your current billing cycle. We will not charge you again after you cancel." },
      { h: "No partial or unused-balance refunds", p: "We do not refund unused queries, remaining wallet balance, or partial billing periods. After cancellation, any remaining allowance expires at the end of the current cycle." },
      { h: "Charged in error?", p: "If you believe you were charged incorrectly, contact us through the support options in your dashboard with your account email and the charge in question, and we will review it." },
    ],
  },
};

export function LegalPage({ doc }: { doc: Doc }) {
  const c = CONTENT[doc];
  return (
    <div className="min-h-screen bg-background text-foreground">
      <div className="fixed top-4 right-4 z-20"><ThemeToggle /></div>
      <div className="max-w-2xl mx-auto px-5 py-12 sm:py-16">
        <Link href="/signup" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors mb-8">
          <ArrowRight className="w-4 h-4 rotate-180" /> Back
        </Link>
        <div className="flex items-center gap-2 mb-1">
          <img src="/favicon.svg" alt="BotPlexus" className="w-7 h-7 rounded-lg" />
          <span className="font-semibold tracking-tight">BotPlexus</span>
        </div>
        <h1 className="text-3xl font-semibold tracking-tight mt-4">{c.title}</h1>
        <p className="text-xs text-muted-foreground mt-1">Last updated {UPDATED}</p>
        <div className="mt-8 space-y-6">
          {c.sections.map((s) => (
            <section key={s.h}>
              <h2 className="text-base font-semibold mb-1.5">{s.h}</h2>
              <p className="text-sm text-muted-foreground leading-relaxed">{s.p}</p>
            </section>
          ))}
        </div>
        <div className="mt-10 pt-6 border-t border-border text-sm text-muted-foreground flex flex-wrap gap-x-5 gap-y-2">
          <Link href="/terms" className="hover:text-foreground transition-colors">Terms of Service</Link>
          <Link href="/privacy" className="hover:text-foreground transition-colors">Privacy Policy</Link>
          <Link href="/refund" className="hover:text-foreground transition-colors">Refund Policy</Link>
        </div>
      </div>
    </div>
  );
}

export function Terms() { return <LegalPage doc="terms" />; }
export function Privacy() { return <LegalPage doc="privacy" />; }
export function Refund() { return <LegalPage doc="refund" />; }
