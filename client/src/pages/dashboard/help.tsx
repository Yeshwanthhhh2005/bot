import { motion } from "framer-motion";
import {
  UploadCloud, Code, Brain, Key, HelpCircle, CheckCircle,
  FileText, ChevronDown, Terminal, AlertCircle,
  MessageSquare, Zap, Sparkles, Globe, Palette, Users, BarChart3, Headphones,
} from "lucide-react";
import { useState } from "react";
import { HelpAndComplaints } from "@/components/HelpAndComplaints";

// ── Accordion ──────────────────────────────────────────────────────────────────
function FaqItem({ q, a }: { q: string; a: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-border last:border-0">
      <button
        className="w-full flex items-center justify-between py-4 text-left text-sm font-medium text-foreground hover:text-primary transition-colors"
        onClick={() => setOpen(v => !v)}
      >
        <span>{q}</span>
        <ChevronDown className={`w-4 h-4 shrink-0 ml-4 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <p className="pb-4 text-sm text-muted-foreground leading-relaxed">{a}</p>
      )}
    </div>
  );
}

// ── Section card ───────────────────────────────────────────────────────────────
function Section({ icon: Icon, title, children }: { icon: React.ElementType; title: string; children: React.ReactNode }) {
  return (
    <div className="glass-card rounded-2xl border-border p-6">
      <div className="flex items-center gap-3 mb-5">
        <div className="w-9 h-9 rounded-xl bg-primary/10 flex items-center justify-center">
          <Icon className="w-4.5 h-4.5 text-primary" />
        </div>
        <h2 className="text-lg font-semibold">{title}</h2>
      </div>
      {children}
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function Help() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Help & Documentation</h1>
        <p className="text-muted-foreground mt-2">Everything you need to get the most out of BotPlexus.</p>
      </div>

      {/* ── What is BotPlexus? (product overview) ── */}
      <Section icon={Sparkles} title="What is BotPlexus?">
        <p className="text-sm text-muted-foreground leading-relaxed">
          BotPlexus lets you build your own AI chatbot — trained on your own content — and put it anywhere
          (your website, your app, or your favourite channels) in just a few minutes. No coding required.
          You choose one of two kinds of bot:
        </p>

        <div className="grid sm:grid-cols-2 gap-4 mt-4">
          <div className="rounded-xl border border-border bg-muted/30 p-5">
            <div className="flex items-center gap-2 mb-2">
              <MessageSquare className="w-5 h-5 text-primary" />
              <span className="font-semibold">FAQ Bot</span>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Instantly answers questions using the documents and content you upload. Ideal for customer support,
              help centres, product FAQs, onboarding, and internal knowledge. It only answers from what you give it,
              so replies stay accurate and on-brand — and if it doesn&apos;t know something, it says so instead of
              guessing.
            </p>
          </div>
          <div className="rounded-xl border border-primary/30 bg-primary/5 p-5">
            <div className="flex items-center gap-2 mb-2">
              <Zap className="w-5 h-5 text-primary" />
              <span className="font-semibold">Agentic Bot</span>
              <span className="text-[9px] font-bold uppercase tracking-wider bg-primary/15 text-primary rounded px-1.5 py-0.5">Pro+</span>
            </div>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Does everything the FAQ bot does, and also <span className="text-foreground font-medium">takes action</span>.
              Connect your tools and it can book meetings, raise support tickets, capture leads, look up orders, and run
              multi-step tasks for the visitor — so it doesn&apos;t just answer, it gets things done.
            </p>
          </div>
        </div>

        <h3 className="text-foreground font-medium mt-6 mb-3">What you can do</h3>
        <div className="grid sm:grid-cols-2 gap-x-6 gap-y-3">
          {[
            { Icon: UploadCloud, label: "Train it on your content", desc: "Upload PDFs, Word docs, spreadsheets, text, and more — or import directly from a website URL. The bot learns only from what you provide." },
            { Icon: Palette, label: "Make it yours", desc: "Set the name, avatar/icon, welcome message, and colours. Pick from 60+ ready-made themes, and (on Pro and Business) add your own custom CSS." },
            { Icon: Brain, label: "Shape how it talks", desc: "In Behavior, choose the tone, personality, language, and reply length, and add guardrails so it stays on-topic." },
            { Icon: Code, label: "Embed it anywhere", desc: "Drop a one-line snippet on any website, add it as a floating bubble or a full-screen panel, or put it inside your iOS / Android app." },
            { Icon: Globe, label: "Go multi-channel", desc: "Connect channels like WhatsApp, Slack, and Telegram so people can chat with your bot where they already are." },
            { Icon: Users, label: "Capture leads & hand off", desc: "Collect visitor details as leads, and hand the conversation to a human agent whenever the visitor needs one." },
            { Icon: Headphones, label: "Voice & quick replies", desc: "Visitors can talk to the bot using voice input, and tap starter questions to get going faster." },
            { Icon: BarChart3, label: "See what's happening", desc: "Review conversations, analytics, satisfaction, and the questions your bot couldn't answer — then improve it." },
          ].map(({ Icon, label, desc }) => (
            <div key={label} className="flex gap-3">
              <Icon className="w-4 h-4 text-primary shrink-0 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-foreground">{label}</p>
                <p className="text-xs text-muted-foreground leading-relaxed mt-0.5">{desc}</p>
              </div>
            </div>
          ))}
        </div>

        <p className="text-xs text-muted-foreground leading-relaxed mt-5">
          On the Standard plan and above your bot also has <span className="text-foreground font-medium">chat memory</span>,
          so it remembers earlier messages in the same conversation and handles follow-up questions naturally. Your plan
          sets how many projects (separate chatbots), monthly questions, documents, and features you get — the whole plan
          is shared across all of your chatbots.
        </p>
      </Section>

      {/* ── Help & Complaints (formal ticketing), placed near the top so
          users in distress reach it; docs sit below for browsing. ── */}
      <Section icon={AlertCircle} title="Help & Complaints">
        <HelpAndComplaints />
      </Section>

      {/* ── Getting Started ── */}
      <Section icon={CheckCircle} title="Getting Started">
        <div className="grid md:grid-cols-3 gap-4">
          {[
            {
              step: "1",
              icon: UploadCloud,
              title: "Upload your documents",
              desc: "Go to File Upload and drag in your PDFs, Word files, CSVs, or any supported format. The bot learns only from what you upload.",
            },
            {
              step: "2",
              icon: Brain,
              title: "Configure your chatbot",
              desc: "Head to Customization to set your bot's name, avatar, and colors. Use Behavior to choose tone, language, and response style.",
            },
            {
              step: "3",
              icon: Code,
              title: "Embed on your website",
              desc: "Copy the one-line script tag from the Embedded Widget page and paste it before </body> on any HTML page.",
            },
          ].map(({ step, icon: StepIcon, title, desc }) => (
            <div key={step} className="relative bg-muted/40 rounded-xl p-5">
              <div className="w-7 h-7 rounded-full bg-primary/15 text-primary text-sm font-bold flex items-center justify-center mb-3">
                {step}
              </div>
              <div className="flex items-center gap-2 mb-2">
                <StepIcon className="w-4 h-4 text-primary" />
                <span className="font-medium text-sm">{title}</span>
              </div>
              <p className="text-xs text-muted-foreground leading-relaxed">{desc}</p>
            </div>
          ))}
        </div>
      </Section>

      {/* ── Supported File Types ── */}
      <Section icon={FileText} title="Supported File Types">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-muted-foreground text-xs">
                <th className="text-left py-2 pr-4 font-medium">Format</th>
                <th className="text-left py-2 pr-4 font-medium">Extensions</th>
                <th className="text-left py-2 font-medium">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {[
                ["PDF", ".pdf", "Text-based PDFs only. Scanned image PDFs are not supported."],
                ["Word", ".docx", "Paragraphs and tables extracted."],
                ["CSV", ".csv", "Each row is formatted as key-value pairs."],
                ["Text", ".txt", "Plain text, no formatting needed."],
                ["Excel", ".xlsx", "All sheets; rows formatted as key-value pairs."],
                ["Markdown", ".md", "Parsed as plain text, headings preserved."],
                ["HTML", ".html, .htm", "HTML tags stripped; clean text extracted."],
                ["JSON", ".json", "Flattened into a readable key: value format."],
              ].map(([fmt, ext, note]) => (
                <tr key={fmt} className="hover:bg-muted/30 transition-colors">
                  <td className="py-2.5 pr-4 font-medium">{fmt}</td>
                  <td className="py-2.5 pr-4 text-muted-foreground font-mono text-xs">{ext}</td>
                  <td className="py-2.5 text-muted-foreground text-xs">{note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-4 text-xs text-muted-foreground bg-muted/40 rounded-lg px-3 py-2">
          Maximum file size: 50 MB per file. You can upload up to 20 files at once.
        </p>
      </Section>

      {/* ── Widget Customization ── */}
      <Section icon={Code} title="Widget Customization">
        <div className="space-y-4 text-sm">
          <p className="text-muted-foreground">
            Configure your widget's appearance and behavior from the <strong className="text-foreground">Customization</strong> and <strong className="text-foreground">Behavior</strong> pages.
          </p>
          <div className="grid md:grid-cols-2 gap-3">
            {[
              { label: "Bot Name", desc: "The display name shown in the chat header." },
              { label: "Avatar", desc: "Upload an image or use a default icon for your bot." },
              { label: "Theme Color", desc: "The primary accent color for the chat bubble and buttons." },
              { label: "Welcome Message", desc: "The first message users see when they open the chat." },
              { label: "Personality", desc: "Friendly, Formal, Concise, or Supportive, controls the tone of answers." },
              { label: "Language", desc: "The language the bot will respond in (defaults to English)." },
              { label: "Response Length", desc: "Short, Medium, or Long, how detailed the answers are." },
              { label: "Strict Mode", desc: "When enabled, the bot only answers questions found in your documents." },
              { label: "Custom Instructions", desc: "Extra guidance for the bot, e.g. 'Always sign off with our company name'." },
            ].map(({ label, desc }) => (
              <div key={label} className="bg-muted/40 rounded-lg px-3 py-2.5">
                <span className="font-medium text-foreground">{label}</span>
                <p className="text-xs text-muted-foreground mt-0.5">{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </Section>

      {/* ── API Access ── */}
      <Section icon={Key} title="API Access">
        <div className="space-y-4 text-sm text-muted-foreground">
          <p>
            Use API keys to integrate BotPlexus into your own applications. Keys are created in the{" "}
            <strong className="text-foreground">API Keys</strong> page.
          </p>
          <div className="space-y-2">
            <h3 className="text-foreground font-medium">How to create a key</h3>
            <ol className="list-decimal list-inside space-y-1 text-xs leading-relaxed">
              <li>Go to <strong className="text-foreground">API Keys</strong> in the sidebar.</li>
              <li>Click <strong className="text-foreground">Generate new key</strong> and give it a name.</li>
              <li>Copy the key, it's shown only once. Store it securely.</li>
            </ol>
          </div>
          <div className="space-y-2">
            <h3 className="text-foreground font-medium">Example request</h3>
            <pre className="bg-muted rounded-lg px-4 py-3 text-xs overflow-x-auto leading-relaxed text-foreground/90">
{`curl -X POST https://your-domain.com/api/query \\
  -H "Authorization: Bearer sk-bg-YOUR_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"question": "How do I reset my password?", "project_id": "YOUR_PROJECT_ID"}'`}
            </pre>
          </div>
          <div className="grid grid-cols-3 gap-3 mt-2">
            {[
              { plan: "Free", limit: "100 queries / month" },
              { plan: "Growth", limit: "2,000 queries / month" },
              { plan: "Pro+", limit: "Unlimited queries" },
            ].map(({ plan, limit }) => (
              <div key={plan} className="bg-muted/40 rounded-lg px-3 py-2.5 text-center">
                <p className="font-medium text-foreground text-xs">{plan}</p>
                <p className="text-xs mt-0.5">{limit}</p>
              </div>
            ))}
          </div>
        </div>
      </Section>

      {/* ── SDK & API ── */}
      <Section icon={Terminal} title="SDK & API">
        <div className="space-y-6 text-sm text-muted-foreground">
          <p>
            Integrate BotPlexus programmatically using our official SDKs or the raw HTTP streaming API.
          </p>

          {/* JavaScript */}
          <div className="space-y-2">
            <h3 className="text-foreground font-medium flex items-center gap-2">
              <span className="w-5 h-5 rounded bg-yellow-100 text-yellow-700 text-xs font-bold flex items-center justify-center">JS</span>
              JavaScript / TypeScript
            </h3>
            <pre className="bg-muted rounded-lg px-4 py-3 text-xs overflow-x-auto leading-relaxed text-foreground/90">
{`# Install
npm install @botgpt/sdk

# Basic usage
import { BotPlexus } from "@botgpt/sdk";

const bot = new BotPlexus({
  projectId: "YOUR_PROJECT_ID",
  baseUrl: "https://your-domain.com",
});

// One-shot
const result = await bot.ask("How do I reset my password?");
console.log(result.answer);

// Streaming
for await (const token of bot.stream("What's your return policy?")) {
  process.stdout.write(token);
}`}
            </pre>
          </div>

          {/* Python */}
          <div className="space-y-2">
            <h3 className="text-foreground font-medium flex items-center gap-2">
              <span className="w-5 h-5 rounded bg-blue-100 text-blue-700 text-xs font-bold flex items-center justify-center">Py</span>
              Python
            </h3>
            <pre className="bg-muted rounded-lg px-4 py-3 text-xs overflow-x-auto leading-relaxed text-foreground/90">
{`# Install
pip install botgpt

# Sync client
from botgpt import BotPlexus

bot = BotPlexus(project_id="YOUR_PROJECT_ID", base_url="https://your-domain.com")
result = bot.ask("How do I reset my password?")
print(result.answer)

# Streaming
for token in bot.stream("What's your return policy?"):
    print(token, end="", flush=True)

# Async client
import asyncio
from botgpt import AsyncBotPlexus

async def main():
    bot = AsyncBotPlexus(project_id="YOUR_PROJECT_ID", base_url="https://your-domain.com")
    async for token in bot.stream("Tell me about shipping"):
        print(token, end="", flush=True)

asyncio.run(main())`}
            </pre>
          </div>

          {/* Session continuity */}
          <div className="bg-muted/40 rounded-lg px-3 py-2.5 text-xs leading-relaxed">
            <strong className="text-foreground">Session continuity:</strong> Both SDKs automatically manage the{" "}
            <code className="bg-muted rounded px-1">session_id</code> across calls so conversations stay in context.
            Call <code className="bg-muted rounded px-1">bot.reset_session()</code> to start a fresh conversation.
          </div>
        </div>
      </Section>

      {/* ── Troubleshooting FAQ ── */}
      <Section icon={HelpCircle} title="Troubleshooting FAQ">
        <div className="divide-y divide-border">
          <FaqItem
            q="My bot gives wrong or generic answers"
            a="Upload more documents that cover the specific topics users are asking about. You can also enable Strict Mode (in Behavior) so the bot only answers from your documents instead of guessing. Check the Knowledge Gaps section in Analytics to see which questions are missing good matches."
          />
          <FaqItem
            q="Documents are stuck in processing"
            a="Check that your file is in a supported format and under 50 MB. Scanned PDFs (images) are not supported, only text-based PDFs work. Use the Reprocess button on the File Upload page to retry. If the error persists, try re-uploading the file."
          />
          <FaqItem
            q="The widget doesn't appear on my website"
            a="Make sure you copied the full script tag from the Embedded Widget page, including the correct project ID. The script must be placed before the closing </body> tag. Also check your browser console for CORS errors, if you're self-hosting, add your domain to the CORS_ORIGINS environment variable."
          />
          <FaqItem
            q="Responses are too slow"
            a="Try setting Response Length to 'Short' in Behavior settings, shorter responses take less time to generate. Performance also depends on document count; having too many tiny documents can slow the bot down. Consider merging related content into fewer, larger files."
          />
          <FaqItem
            q="How do I update the bot's knowledge?"
            a="Simply upload new or updated documents from the File Upload page. Documents are processed and embedded automatically in the background. You can also delete outdated documents to prevent old information from appearing in answers."
          />
          <FaqItem
            q="Can the bot handle multiple languages?"
            a="Yes. Set the Language option in Behavior to your preferred language. The bot will respond in that language regardless of what language the user asks in. For best results, upload documents in the same language."
          />
        </div>
      </Section>

      <div className="text-center text-xs text-muted-foreground py-4">
        Still stuck?{" "}
        <a
          href="mailto:support@botgpt.ai"
          className="text-primary hover:underline"
        >
          Contact support
        </a>.
      </div>
    </motion.div>
  );
}
