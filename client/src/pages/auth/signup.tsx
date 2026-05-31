import { useState, useEffect, useRef } from "react";
import { Link, useLocation } from "wouter";
import { motion } from "framer-motion";
import { ArrowRight, MailCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ThemeToggle } from "@/components/theme-toggle";
import { OAuthButtons } from "@/components/OAuthButtons";
import { supabase } from "@/lib/supabase";
import { friendlyAuthError } from "@/lib/authErrors";

const RESEND_SECONDS = 60;

export default function Signup() {
  const [, setLocation] = useLocation();
  const [mode, setMode] = useState<"form" | "otp">("form");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  // OTP state
  const [email, setEmail] = useState("");
  const [otp, setOtp] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [resendIn, setResendIn] = useState(RESEND_SECONDS);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Countdown for the "Resend code" button (only while on the OTP screen).
  useEffect(() => {
    if (mode !== "otp") return;
    timerRef.current = setInterval(() => {
      setResendIn((s) => (s <= 1 ? 0 : s - 1));
    }, 1000);
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [mode]);

  const startCountdown = () => setResendIn(RESEND_SECONDS);

  const handleSignup = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setIsLoading(true);

    const form = e.currentTarget;
    const name = (form.elements.namedItem("name") as HTMLInputElement).value.trim();
    const emailVal = (form.elements.namedItem("email") as HTMLInputElement).value.trim();
    const password = (form.elements.namedItem("password") as HTMLInputElement).value;

    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      setIsLoading(false);
      return;
    }

    try {
      const { data, error: authError } = await supabase.auth.signUp({
        email: emailVal,
        password,
        options: {
          data: { name },
          // Magic-link fallback target if a project still has links enabled.
          emailRedirectTo: `${window.location.origin}/login`,
        },
      });
      if (authError) throw authError;

      if (data.session) {
        // Email confirmation disabled in Supabase → straight to the dashboard.
        setLocation("/app/widget");
        return;
      }
      // Email confirmation on → Supabase emailed a 6-digit code. Go to OTP screen.
      setEmail(emailVal);
      setMode("otp");
      startCountdown();
      setInfo(`We sent a 6-digit code to ${emailVal}. It expires in 10 minutes.`);
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setIsLoading(false);
    }
  };

  const handleVerify = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    const code = otp.trim();
    if (code.length !== 6 || !/^\d{6}$/.test(code)) {
      setError("Enter the 6-digit code from your email.");
      return;
    }
    setVerifying(true);
    try {
      const { error: vErr } = await supabase.auth.verifyOtp({
        email,
        token: code,
        type: "signup",
      });
      if (vErr) {
        // Distinguish "wrong code" from "expired" for a clearer message.
        const raw = vErr.message.toLowerCase();
        if (raw.includes("expired")) {
          setError("That code has expired. Tap “Resend code” to get a new one.");
        } else {
          setError("Invalid code, please try again.");
        }
        return;
      }
      // Verified → session is now active; onAuthStateChange will sync. Go in.
      setLocation("/app/widget");
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setVerifying(false);
    }
  };

  const handleResend = async () => {
    if (resendIn > 0) return;
    setError(null);
    setInfo(null);
    try {
      const { error: rErr } = await supabase.auth.resend({ type: "signup", email });
      if (rErr) throw rErr;
      startCountdown();
      setInfo("A new code is on its way. It expires in 10 minutes.");
    } catch (err) {
      setError(friendlyAuthError(err));
    }
  };

  return (
    <div className="min-h-screen bg-background flex flex-col justify-center py-12 sm:px-6 lg:px-8 relative overflow-hidden">
      <div className="fixed top-4 right-4 z-20">
        <ThemeToggle />
      </div>
      <Link href="/" className="fixed top-4 left-4 z-20 flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
        <ArrowRight className="w-4 h-4 rotate-180" />
        Home
      </Link>
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[300px] bg-primary/10 blur-[120px] rounded-full opacity-50 pointer-events-none" />

      <div className="sm:mx-auto sm:w-full sm:max-w-md z-10">
        <Link href="/">
          <div className="flex justify-center items-center gap-2 cursor-pointer mb-6">
            <img src="/favicon.svg" alt="BotBlend" className="w-10 h-10 rounded-xl" />
          </div>
        </Link>
        <h2 className="mt-2 text-center text-3xl font-semibold tracking-tight text-foreground">
          {mode === "form" ? "Create an account" : "Verify your email"}
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          {mode === "form"
            ? "Start building your AI agent for free"
            : `Enter the 6-digit code sent to ${email}`}
        </p>
      </div>

      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="mt-8 sm:mx-auto sm:w-full sm:max-w-md z-10"
      >
        <div className="glass-card py-8 px-4 shadow-2xl sm:rounded-2xl sm:px-10">
          {mode === "form" ? (
            <>
              <form className="space-y-5" onSubmit={handleSignup}>
                <div>
                  <Label htmlFor="name" className="text-muted-foreground">Full Name</Label>
                  <div className="mt-1">
                    <Input id="name" name="name" type="text" required
                      className="bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50" placeholder="John Doe" />
                  </div>
                </div>
                <div>
                  <Label htmlFor="email" className="text-muted-foreground">Email address</Label>
                  <div className="mt-1">
                    <Input id="email" name="email" type="email" autoComplete="email" required
                      className="bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50" placeholder="you@company.com" />
                  </div>
                </div>
                <div>
                  <Label htmlFor="password" className="text-muted-foreground">Password</Label>
                  <div className="mt-1">
                    <Input id="password" name="password" type="password" required minLength={8}
                      className="bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50" placeholder="••••••••" />
                  </div>
                </div>

                {error && <p className="text-sm text-red-400 text-center">{error}</p>}
                {info && <p className="text-sm text-green-400 text-center">{info}</p>}

                <Button type="submit" disabled={isLoading} className="w-full h-11 rounded-lg text-base group">
                  {isLoading ? "Creating account..." : (<>Create Account<ArrowRight className="w-4 h-4 ml-2 opacity-50 group-hover:opacity-100 group-hover:translate-x-1 transition-all" /></>)}
                </Button>
              </form>

              <OAuthButtons onError={setError} />

              <div className="mt-6 text-center text-sm">
                <span className="text-muted-foreground">Already have an account? </span>
                <Link href="/login" className="font-medium text-primary hover:text-primary/80 transition-colors">Sign in</Link>
              </div>
            </>
          ) : (
            <>
              <div className="flex justify-center mb-4">
                <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center">
                  <MailCheck className="w-6 h-6 text-primary" />
                </div>
              </div>
              <form className="space-y-5" onSubmit={handleVerify}>
                <div>
                  <Label htmlFor="otp" className="text-muted-foreground">6-digit code</Label>
                  <div className="mt-1">
                    <Input
                      id="otp" name="otp" inputMode="numeric" autoComplete="one-time-code"
                      maxLength={6} value={otp}
                      onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                      className="bg-background border-input h-12 rounded-lg text-center text-2xl tracking-[0.5em] font-semibold focus-visible:ring-primary/50"
                      placeholder="------" autoFocus
                    />
                  </div>
                </div>

                {error && <p className="text-sm text-red-400 text-center">{error}</p>}
                {info && <p className="text-sm text-green-400 text-center">{info}</p>}

                <Button type="submit" disabled={verifying || otp.length !== 6} className="w-full h-11 rounded-lg text-base">
                  {verifying ? "Verifying..." : "Verify & continue"}
                </Button>
              </form>

              <div className="mt-5 text-center text-sm">
                {resendIn > 0 ? (
                  <span className="text-muted-foreground">Resend code in {resendIn}s</span>
                ) : (
                  <button type="button" onClick={handleResend} className="font-medium text-primary hover:text-primary/80 transition-colors">
                    Resend code
                  </button>
                )}
              </div>
              <div className="mt-3 text-center text-sm">
                <button type="button" onClick={() => { setMode("form"); setError(null); setInfo(null); setOtp(""); }}
                  className="text-muted-foreground hover:text-foreground transition-colors">
                  ← Use a different email
                </button>
              </div>
            </>
          )}
        </div>
      </motion.div>
    </div>
  );
}
