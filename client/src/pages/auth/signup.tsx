import { useState, useEffect, useRef } from "react";
import { Link, useLocation } from "wouter";
import { motion } from "framer-motion";
import { ArrowRight, MailCheck, Eye, EyeOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ThemeToggle } from "@/components/theme-toggle";
import { OAuthButtons } from "@/components/OAuthButtons";
import { supabase } from "@/lib/supabase";
import { friendlyAuthError } from "@/lib/authErrors";

// Code lifetime shown as a countdown. Must match Supabase's Email OTP
// expiry (Authentication → Emails), currently 5 minutes.
const CODE_TTL_SECONDS = 300;

type Errors = Partial<Record<"name" | "business" | "email" | "password" | "confirm" | "terms", string>>;

export default function Signup() {
  const [, setLocation] = useLocation();
  const [mode, setMode] = useState<"form" | "otp">("form");
  const [isLoading, setIsLoading] = useState(false);

  // Form fields
  const [name, setName] = useState("");
  const [business, setBusiness] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);

  // OTP state
  const [otp, setOtp] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [otpError, setOtpError] = useState<string | null>(null);
  const [otpInfo, setOtpInfo] = useState<string | null>(null);
  const [resending, setResending] = useState(false);
  // Seconds left before the emailed code expires — drives the m:ss countdown.
  const [expiresIn, setExpiresIn] = useState(CODE_TTL_SECONDS);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (mode !== "otp") return;
    timerRef.current = setInterval(() => setExpiresIn((s) => (s <= 1 ? 0 : s - 1)), 1000);
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, [mode]);

  // Preview the OTP screen without a real signup: /signup?preview=otp
  // (lets you see the verification UI even while SMTP delivery is being set up).
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("preview") === "otp") {
      setEmail((e) => e || "you@example.com");
      setMode("otp");
      setExpiresIn(CODE_TTL_SECONDS);
    }
  }, []);

  const validate = (): boolean => {
    const e: Errors = {};
    if (!name.trim()) e.name = "Please enter your full name.";
    if (!business.trim()) e.business = "Please enter your business name.";
    if (!email.trim()) e.email = "Please enter your email.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) e.email = "Please enter a valid email address.";
    if (password.length < 8) e.password = "Password must be at least 8 characters.";
    if (confirm !== password) e.confirm = "Passwords don't match.";
    if (!agreed) e.terms = "Please agree to our Terms of Service and Privacy Policy to continue.";
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const handleSignup = async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    setFormError(null);
    if (!validate()) return;
    // Email signup is not an OAuth flow — clear any stale OAuth intent.
    sessionStorage.removeItem("oauth_intent");
    setIsLoading(true);
    try {
      const { data, error: authError } = await supabase.auth.signUp({
        email: email.trim(),
        password,
        options: {
          // Saved to the user's Supabase profile (user_metadata).
          data: { name: name.trim(), business_name: business.trim() },
          emailRedirectTo: `${window.location.origin}/login`,
        },
      });
      if (authError) throw authError;
      // Supabase hides an already-registered (confirmed) email: it returns a
      // user with an EMPTY identities array, no session and no error, and sends
      // no email. Detect that and tell them to sign in, instead of dropping
      // them on an OTP screen waiting for a code that will never arrive.
      const alreadyRegistered = !!data.user && (data.user.identities?.length ?? 0) === 0;
      if (alreadyRegistered) {
        setFormError("This email is already registered. Please sign in instead.");
        return;
      }
      if (data.session) {
        setLocation("/app/widget");
        return;
      }
      setMode("otp");
      setExpiresIn(CODE_TTL_SECONDS);
      setOtpInfo(`We've sent a 6-digit verification code to ${email.trim()}. It expires in 5 minutes.`);
    } catch (err) {
      setFormError(friendlyAuthError(err));
    } finally {
      setIsLoading(false);
    }
  };

  const handleVerify = async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    setOtpError(null);
    const code = otp.trim();
    if (!/^\d{6}$/.test(code)) { setOtpError("Enter the 6-digit code from your email."); return; }
    setVerifying(true);
    try {
      const { error: vErr } = await supabase.auth.verifyOtp({ email: email.trim(), token: code, type: "signup" });
      if (vErr) {
        // Supabase returns the same error (error_code: otp_expired, "Token has
        // expired or is invalid") for a *mistyped* code as for a genuinely
        // expired one — they're indistinguishable by design. So we don't claim
        // the code "expired" (which pushed users to resend when they'd simply
        // fat-fingered a digit); we state both possibilities plainly.
        setOtpError("That code didn't work — it may be mistyped or expired. Re-check the digits, or request a new code below.");
        return;
      }
      setLocation("/app/widget");
    } catch (err) {
      setOtpError(friendlyAuthError(err));
    } finally {
      setVerifying(false);
    }
  };

  const handleResend = async () => {
    if (resending) return; // guard against double-clicks while the request is in flight
    setResending(true);
    setOtpError(null); setOtpInfo(null);
    try {
      const { error: rErr } = await supabase.auth.resend({ type: "signup", email: email.trim() });
      if (rErr) throw rErr;
      setExpiresIn(CODE_TTL_SECONDS);
      setOtpInfo("A new code is on its way. It expires in 5 minutes.");
    } catch (err) {
      setOtpError(friendlyAuthError(err));
    } finally {
      setResending(false);
    }
  };

  const fieldErr = (k: keyof Errors) => errors[k] ? <p className="mt-1 text-xs text-red-400">{errors[k]}</p> : null;
  const inputCls = "bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50";

  return (
    <div className="min-h-screen bg-background flex flex-col justify-center py-12 sm:px-6 lg:px-8 relative overflow-hidden">
      <div className="fixed top-4 right-4 z-20"><ThemeToggle /></div>
      <Link href="/" className="fixed top-4 left-4 z-20 flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
        <ArrowRight className="w-4 h-4 rotate-180" /> Home
      </Link>
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[300px] bg-primary/10 blur-[120px] rounded-full opacity-50 pointer-events-none" />

      <div className="sm:mx-auto sm:w-full sm:max-w-md z-10">
        <Link href="/">
          <div className="flex justify-center items-center gap-2 cursor-pointer mb-6">
            <img src="/favicon.svg" alt="BotPlexus" className="w-10 h-10 rounded-xl" />
          </div>
        </Link>
        <h2 className="mt-2 text-center text-3xl font-semibold tracking-tight text-foreground">
          {mode === "form" ? "Create an account" : "Verify your email"}
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          {mode === "form" ? "Start building your AI agent for free" : `Enter the 6-digit code sent to ${email.trim()}`}
        </p>
      </div>

      <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}
        className="mt-8 sm:mx-auto sm:w-full sm:max-w-md z-10">
        <div className="glass-card py-8 px-4 shadow-2xl sm:rounded-2xl sm:px-10">
          {mode === "form" ? (
            <>
              <form className="space-y-4" onSubmit={handleSignup} noValidate>
                <div>
                  <Label htmlFor="name" className="text-muted-foreground">Full Name</Label>
                  <Input id="name" value={name} onChange={(e) => setName(e.target.value)} className={`mt-1 ${inputCls}`} placeholder="Enter your full name" />
                  {fieldErr("name")}
                </div>
                <div>
                  <Label htmlFor="business" className="text-muted-foreground">Business/Platform Name</Label>
                  <Input id="business" value={business} onChange={(e) => setBusiness(e.target.value)} className={`mt-1 ${inputCls}`} placeholder="Enter your business name" />
                  {fieldErr("business")}
                </div>
                <div>
                  <Label htmlFor="email" className="text-muted-foreground">Email address</Label>
                  <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className={`mt-1 ${inputCls}`} placeholder="Enter your email" />
                  {fieldErr("email")}
                </div>
                <div>
                  <Label htmlFor="password" className="text-muted-foreground">Password</Label>
                  <div className="relative mt-1">
                    <Input id="password" type={showPassword ? "text" : "password"} value={password} onChange={(e) => setPassword(e.target.value)} className={`${inputCls} pr-10`} placeholder="Create a password" />
                    <button type="button" tabIndex={-1} onClick={() => setShowPassword((v) => !v)} aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors">
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  {fieldErr("password")}
                </div>
                <div>
                  <Label htmlFor="confirm" className="text-muted-foreground">Confirm Password</Label>
                  <div className="relative mt-1">
                    <Input id="confirm" type={showConfirm ? "text" : "password"} value={confirm} onChange={(e) => setConfirm(e.target.value)} className={`${inputCls} pr-10`} placeholder="Confirm your password" />
                    <button type="button" tabIndex={-1} onClick={() => setShowConfirm((v) => !v)} aria-label={showConfirm ? "Hide password" : "Show password"}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors">
                      {showConfirm ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  {fieldErr("confirm")}
                </div>

                {/* Terms & policy agreement */}
                <div className="pt-1">
                  <label className="flex items-start gap-2.5 cursor-pointer">
                    <input type="checkbox" checked={agreed}
                      onChange={(e) => { setAgreed(e.target.checked); if (e.target.checked) setErrors((p) => ({ ...p, terms: undefined })); }}
                      className="mt-0.5 h-4 w-4 rounded border-input accent-primary shrink-0" />
                    <span className="text-xs text-muted-foreground leading-relaxed">
                      I agree to BotPlexus's{" "}
                      <a href="/terms" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Terms of Service</a> and{" "}
                      <a href="/privacy" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Privacy Policy</a>.
                    </span>
                  </label>
                  {fieldErr("terms")}
                </div>

                {formError && <p className="text-sm text-red-400 text-center">{formError}</p>}

                <Button type="submit" disabled={isLoading || !agreed} className="w-full h-11 rounded-lg text-base group">
                  {isLoading ? "Creating account..." : (<>Create Account<ArrowRight className="w-4 h-4 ml-2 opacity-50 group-hover:opacity-100 group-hover:translate-x-1 transition-all" /></>)}
                </Button>
              </form>

              <OAuthButtons intent="signup" onError={setFormError} />

              <div className="mt-6 text-center text-sm">
                <span className="text-muted-foreground">Already have an account? </span>
                <Link href="/login" className="font-medium text-primary hover:text-primary/80 transition-colors">Sign In</Link>
              </div>
            </>
          ) : (
            <>
              <div className="flex justify-center mb-3">
                <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center">
                  <MailCheck className="w-6 h-6 text-primary" />
                </div>
              </div>
              <p className="text-sm text-center text-muted-foreground mb-5">
                We've sent a 6-digit verification code to <span className="font-medium text-foreground">{email.trim()}</span>. Please enter it below.
              </p>
              <form className="space-y-4" onSubmit={handleVerify}>
                <Input
                  id="otp" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={otp}
                  onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  className="bg-background border-input h-14 rounded-lg text-center text-3xl tracking-[0.6em] font-semibold focus-visible:ring-primary/50"
                  placeholder="------" autoFocus
                />
                {otpError && <p className="text-sm text-red-400 text-center">{otpError}</p>}
                {otpInfo && <p className="text-sm text-green-400 text-center">{otpInfo}</p>}
                <Button type="submit" disabled={verifying || otp.length !== 6} className="w-full h-11 rounded-lg text-base">
                  {verifying ? "Verifying..." : "Verify Email"}
                </Button>
              </form>
              <p className="mt-4 text-center text-xs text-muted-foreground">
                {expiresIn > 0
                  ? `Your code expires in ${Math.floor(expiresIn / 60)}:${String(expiresIn % 60).padStart(2, "0")}`
                  : "Your code has expired — request a new one below."}
              </p>
              <div className="mt-2 text-center text-sm">
                <span className="text-muted-foreground">Didn't get it? </span>
                <button type="button" onClick={handleResend} disabled={resending}
                  className="font-medium text-primary hover:text-primary/80 transition-colors disabled:opacity-50">
                  {resending ? "Sending…" : "Resend Code"}
                </button>
              </div>
              <div className="mt-3 text-center text-sm">
                <button type="button" onClick={() => { setMode("form"); setOtp(""); setOtpError(null); setOtpInfo(null); }}
                  className="text-muted-foreground hover:text-foreground transition-colors">← Use a different email</button>
              </div>
            </>
          )}
        </div>
      </motion.div>
    </div>
  );
}
