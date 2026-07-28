/**
 * Map raw Supabase auth errors to clear, user-friendly messages.
 * Never surface raw codes/strings to end users.
 */
export function friendlyAuthError(
  err: unknown,
  fallback = "Something went wrong. Please try again.",
): string {
  const raw = (err instanceof Error ? err.message : String(err ?? "")).toLowerCase();
  if (!raw) return fallback;

  // Email send failures (SMTP misconfigured / provider rejecting) — Supabase
  // returns "Error sending confirmation email" / "...recovery email".
  if (raw.includes("error sending") || raw.includes("sending confirmation") ||
      raw.includes("sending recovery") || raw.includes("sending magic") ||
      raw.includes("unexpected_failure"))
    return "We couldn't send the email just now. Please try again in a minute — if it keeps happening, contact support.";

  if (raw.includes("invalid login credentials"))
    return "Incorrect email or password.";
  if (raw.includes("email not confirmed"))
    return "Please verify your email first — enter the code we sent to your inbox.";
  if (raw.includes("already registered") || raw.includes("already been registered") || raw.includes("user already exists"))
    return "An account with this email already exists. Try signing in instead.";
  if (raw.includes("token has expired") || raw.includes("expired or is invalid") ||
      (raw.includes("otp") && (raw.includes("invalid") || raw.includes("expired"))) ||
      raw.includes("invalid token"))
    return "That code is invalid or has expired. Please request a new one.";
  if (raw.includes("for security purposes") || raw.includes("rate limit") ||
      raw.includes("too many") || raw.includes("over_email_send_rate_limit"))
    return "Too many attempts. Please wait a minute and try again.";
  // Reused / breached passwords (Supabase leaked-password protection via
  // HaveIBeenPwned — enabled by default on newer projects). These come back as
  // "Password is known to be weak and easy to guess" / a pwned-password error
  // and must NOT collapse to the generic fallback, or the user has no idea why
  // their reset "just fails".
  if (raw.includes("known to be weak") || raw.includes("easy to guess") ||
      raw.includes("pwned") || raw.includes("data breach") || raw.includes("leaked") ||
      raw.includes("weak_password"))
    return "That password showed up in a known data breach. Please choose a stronger, more unique password.";
  // Recovery: Supabase rejects reusing the current password.
  if (raw.includes("should be different") || raw.includes("different from the old") ||
      raw.includes("same as the old") || raw.includes("same_password"))
    return "Your new password must be different from your current one.";
  // Supabase character-class policy: "Password should contain at least one
  // character of each: [letters], [digits]" → we require a letter + a number.
  if (raw.includes("should contain at least one character") || raw.includes("one character of each"))
    return "Password must include at least one letter and one number.";
  if (raw.includes("password should be") || raw.includes("password must") || raw.includes("weak password"))
    return "Password must be at least 8 characters, including a letter and a number.";
  if (raw.includes("unable to validate email") || raw.includes("invalid email") || raw.includes("invalid format"))
    return "Please enter a valid email address.";
  if (raw.includes("provider is not enabled") || raw.includes("not enabled"))
    return "This sign-in method isn't available yet. Please use email, or contact support.";
  if (raw.includes("network") || raw.includes("failed to fetch") || raw.includes("load failed"))
    return "Network error. Check your connection and try again.";
  if (raw.includes("email link is invalid"))
    return "That verification link is invalid or expired. Please request a new code.";

  return fallback;
}
