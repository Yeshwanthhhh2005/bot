/**
 * BotPlexus JavaScript / TypeScript SDK
 *
 * Minimal usage:
 *   import { BotPlexus } from "@botgpt/sdk";
 *   const bot = new BotPlexus({ projectId: "proj_...", baseUrl: "https://your-instance.com" });
 *   await bot.ask("How do I reset my password?");
 *
 * Streaming usage:
 *   for await (const token of bot.stream("How do I reset my password?")) {
 *     process.stdout.write(token);
 *   }
 */

export interface BotPlexusOptions {
  /** Your BotPlexus project ID */
  projectId: string;
  /** Base URL of your BotPlexus deployment (no trailing slash) */
  baseUrl: string;
  /** Optional: persist a session ID to maintain conversation context */
  sessionId?: string;
  /** Optional: timeout in milliseconds (default: 30_000) */
  timeoutMs?: number;
}

export interface AskResult {
  answer: string;
  sessionId: string | null;
  messageId: string | null;
  sources: string[];
  lowConfidence: boolean;
  suggestedTopics: string[];
  actionTaken: string | null;
}

export interface StreamEvent {
  type: "session_id" | "token" | "message_id" | "done" | "error";
  content?: string;
  session_id?: string | null;
  low_confidence?: boolean;
  suggested_topics?: string[];
  action_taken?: string | null;
}

export class BotPlexus {
  private projectId: string;
  private baseUrl: string;
  private sessionId: string | null;
  private timeoutMs: number;

  constructor(options: BotPlexusOptions) {
    this.projectId = options.projectId;
    this.baseUrl = options.baseUrl.replace(/\/$/, "");
    this.sessionId = options.sessionId ?? null;
    this.timeoutMs = options.timeoutMs ?? 30_000;
  }

  /** Current session ID (set automatically after first message) */
  get currentSessionId(): string | null {
    return this.sessionId;
  }

  /**
   * Ask a question and wait for the full answer.
   * Internally uses the streaming endpoint for efficiency.
   */
  async ask(question: string): Promise<AskResult> {
    const result: AskResult = {
      answer: "",
      sessionId: this.sessionId,
      messageId: null,
      sources: [],
      lowConfidence: false,
      suggestedTopics: [],
      actionTaken: null,
    };

    for await (const event of this._streamRaw(question)) {
      if (event.type === "session_id" && event.content) {
        this.sessionId = event.content;
        result.sessionId = event.content;
      } else if (event.type === "token" && event.content) {
        result.answer += event.content;
      } else if (event.type === "message_id" && event.content) {
        result.messageId = event.content;
      } else if (event.type === "done") {
        result.lowConfidence = event.low_confidence ?? false;
        result.suggestedTopics = event.suggested_topics ?? [];
        result.actionTaken = event.action_taken ?? null;
        if (event.session_id) {
          this.sessionId = event.session_id;
          result.sessionId = event.session_id;
        }
      } else if (event.type === "error") {
        throw new Error(event.content ?? "Unknown BotPlexus error");
      }
    }

    return result;
  }

  /**
   * Stream tokens for a question.
   * Yields each text token as it arrives.
   *
   * @example
   * for await (const token of bot.stream("Hello")) {
   *   process.stdout.write(token);
   * }
   */
  async *stream(question: string): AsyncGenerator<string> {
    for await (const event of this._streamRaw(question)) {
      if (event.type === "session_id" && event.content) {
        this.sessionId = event.content;
      } else if (event.type === "token" && event.content) {
        yield event.content;
      } else if (event.type === "done" && event.session_id) {
        this.sessionId = event.session_id;
      } else if (event.type === "error") {
        throw new Error(event.content ?? "Unknown BotPlexus error");
      }
    }
  }

  /** Reset the session (starts a fresh conversation) */
  resetSession(): void {
    this.sessionId = null;
  }

  private async *_streamRaw(question: string): AsyncGenerator<StreamEvent> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    let response: Response;
    try {
      response = await fetch(`${this.baseUrl}/api/widget/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: this.projectId,
          question,
          session_id: this.sessionId,
        }),
        signal: controller.signal,
      });
    } catch (err: unknown) {
      clearTimeout(timer);
      if (err instanceof Error && err.name === "AbortError") {
        throw new Error(`BotPlexus request timed out after ${this.timeoutMs}ms`);
      }
      throw err;
    }

    if (!response.ok) {
      clearTimeout(timer);
      const body = await response.text().catch(() => "");
      throw new Error(`BotPlexus HTTP ${response.status}: ${body}`);
    }

    if (!response.body) {
      clearTimeout(timer);
      throw new Error("BotPlexus: response body is null");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (line.startsWith("data: ")) {
            const raw = line.slice(6).trim();
            if (!raw) continue;
            try {
              yield JSON.parse(raw) as StreamEvent;
            } catch {
              // ignore malformed SSE lines
            }
          }
        }
      }
    } finally {
      clearTimeout(timer);
      reader.releaseLock();
    }
  }
}

export default BotPlexus;
