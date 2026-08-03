import React, { Suspense, useEffect } from "react";
import { Switch, Route, useLocation } from "wouter";
import { ThemeProvider } from "next-themes";
import { queryClient } from "./lib/queryClient";
import { QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import NotFound from "@/pages/not-found";
import { AuthProvider } from "@/hooks/useAuth";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { supabase } from "@/lib/supabase";

function RedirectToWidget() {
  const [, setLocation] = useLocation();
  useEffect(() => {
    setLocation("/app/widget");
  }, [setLocation]);
  return null;
}

/**
 * Catch a password-recovery token that Supabase dropped on the wrong route.
 * When the "Reset Password" email's redirect isn't in Supabase's allowlist it
 * falls back to the Site URL (the home page) — so the token lands on "/" instead
 * of "/reset-password" and the user just sees the landing page. This forwards
 * any recovery token (token_hash in the query, or a PASSWORD_RECOVERY session
 * parsed from the URL) to the reset page so the flow completes regardless of the
 * Supabase URL configuration.
 */
function RecoveryRedirect() {
  const [location, setLocation] = useLocation();
  useEffect(() => {
    if (location.startsWith("/reset-password")) return;
    // A token_hash recovery link that landed off-route: forward it verbatim
    // (query preserved) so the reset page can verify it. No session exists yet
    // for this shape, so it's safe to navigate immediately.
    const q = new URLSearchParams(window.location.search);
    if (q.get("type") === "recovery" && q.get("token_hash")) {
      setLocation("/reset-password" + window.location.search);
      return;
    }
    // Implicit (#access_token) and PKCE (?code=) recovery: Supabase parses the
    // URL and fires PASSWORD_RECOVERY once the session is established — forward
    // then, so we don't race detectSessionInUrl and drop the token.
    const { data: { subscription } } = supabase.auth.onAuthStateChange((event) => {
      if (event === "PASSWORD_RECOVERY") setLocation("/reset-password");
    });
    return () => subscription.unsubscribe();
  }, [location, setLocation]);
  return null;
}

// Public pages — small, loaded eagerly
import Landing from "@/pages/landing";
import Pricing from "@/pages/pricing";
import Login from "@/pages/auth/login";
import Signup from "@/pages/auth/signup";
import ResetPassword from "@/pages/auth/reset-password";
import { Terms, Privacy, Refund } from "@/pages/legal";

// Dashboard layout — also small enough to keep eager (it's a shell)
import DashboardLayout from "@/components/layouts/DashboardLayout";

// Dashboard pages — code-split so they only load when the user navigates there
const EmbedWidget    = React.lazy(() => import("./pages/dashboard/embed"));
const HelpEmbed      = React.lazy(() => import("./pages/dashboard/help-embed"));
const FileUpload     = React.lazy(() => import("./pages/dashboard/upload"));
const Analytics      = React.lazy(() => import("./pages/dashboard/analytics"));
const Performance    = React.lazy(() => import("./pages/dashboard/performance"));
const Customization  = React.lazy(() => import("./pages/dashboard/customization"));
const Behavior       = React.lazy(() => import("./pages/dashboard/behavior"));
const Settings       = React.lazy(() => import("./pages/dashboard/settings"));
const DashboardPricing = React.lazy(() => import("./pages/dashboard/pricing"));
const Conversations  = React.lazy(() => import("./pages/dashboard/conversations"));
const ApiKeys        = React.lazy(() => import("./pages/dashboard/api-keys"));
const Handoffs       = React.lazy(() => import("./pages/dashboard/handoffs"));
const VoiceAgent     = React.lazy(() => import("./pages/dashboard/voice"));
const Help           = React.lazy(() => import("./pages/dashboard/help"));
const Usage          = React.lazy(() => import("./pages/dashboard/usage"));
const Leads          = React.lazy(() => import("./pages/dashboard/leads"));
const Webhooks       = React.lazy(() => import("./pages/dashboard/webhooks"));
const Templates      = React.lazy(() => import("./pages/dashboard/templates"));
const Integrations   = React.lazy(() => import("./pages/dashboard/integrations"));
const Actions          = React.lazy(() => import("./pages/dashboard/actions"));
const Team             = React.lazy(() => import("./pages/dashboard/team"));
const Contacts         = React.lazy(() => import("./pages/dashboard/contacts"));
const Suggestions      = React.lazy(() => import("./pages/dashboard/suggestions"));
const BusinessMetrics  = React.lazy(() => import("./pages/dashboard/business-metrics"));
const AgentPage        = React.lazy(() => import("./pages/dashboard/agent"));
const CustomersPage    = React.lazy(() => import("./pages/dashboard/customers"));
const QuickQuestions   = React.lazy(() => import("./pages/dashboard/quick-questions"));
const Notifications    = React.lazy(() => import("./pages/dashboard/notifications"));
const Feedback         = React.lazy(() => import("./pages/dashboard/feedback"));

// Skeleton shown while a lazy page chunk is loading
function PageSkeleton() {
  return (
    <div className="p-6 space-y-6 animate-pulse">
      {/* Page title bar */}
      <div className="h-8 w-48 rounded-lg bg-muted" />
      {/* Stat cards row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="h-24 rounded-xl bg-muted" />
        ))}
      </div>
      {/* Main content block */}
      <div className="h-64 rounded-xl bg-muted" />
      {/* Secondary row */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="h-40 rounded-xl bg-muted" />
        <div className="h-40 rounded-xl bg-muted" />
      </div>
    </div>
  );
}

function Router() {
  return (
    <ErrorBoundary>
    <RecoveryRedirect />
    <Switch>
      <Route path="/" component={Landing} />
      <Route path="/pricing" component={Pricing} />
      <Route path="/login" component={Login} />
      <Route path="/signup" component={Signup} />
      <Route path="/reset-password" component={ResetPassword} />
      <Route path="/terms" component={Terms} />
      <Route path="/privacy" component={Privacy} />
      <Route path="/refund" component={Refund} />

      {/* Dashboard Routes — protected, require valid JWT */}
      <Route path="/app/*">
        <ProtectedRoute>
          <DashboardLayout>
            <Suspense fallback={<PageSkeleton />}>
              <Switch>
                <Route path="/app/widget"        component={EmbedWidget} />
                <Route path="/app/help-embed"    component={HelpEmbed} />
                <Route path="/app/upload"        component={FileUpload} />
                <Route path="/app/analytics"     component={Analytics} />
                <Route path="/app/conversations" component={Conversations} />
                <Route path="/app/performance"   component={Performance} />
                <Route path="/app/customization" component={Customization} />
                <Route path="/app/behavior"      component={Behavior} />
                <Route path="/app/api-keys"      component={ApiKeys} />
                <Route path="/app/leads"         component={Leads} />
                <Route path="/app/webhooks"      component={Webhooks} />
                <Route path="/app/templates"     component={Templates} />
                <Route path="/app/handoffs"      component={Handoffs} />
                <Route path="/app/voice"         component={VoiceAgent} />
                <Route path="/app/settings"      component={Settings} />
                <Route path="/app/pricing"       component={DashboardPricing} />
                <Route path="/app/usage"         component={Usage} />
                <Route path="/app/integrations"  component={Integrations} />
                <Route path="/app/actions"       component={Actions} />
                <Route path="/app/contacts"      component={Contacts} />
                <Route path="/app/team"          component={Team} />
                <Route path="/app/suggestions"   component={Suggestions} />
                <Route path="/app/business"      component={BusinessMetrics} />
                <Route path="/app/agent"           component={AgentPage} />
                <Route path="/app/customers"       component={CustomersPage} />
                <Route path="/app/quick-questions" component={QuickQuestions} />
                <Route path="/app/notifications" component={Notifications} />
                <Route path="/app/feedback"      component={Feedback} />
                <Route path="/app/help"          component={Help} />
                <Route path="/app"               component={RedirectToWidget} />
                <Route                           component={EmbedWidget} />
              </Switch>
            </Suspense>
          </DashboardLayout>
        </ProtectedRoute>
      </Route>

      <Route component={NotFound} />
    </Switch>
    </ErrorBoundary>
  );
}

function App() {
  return (
    <ThemeProvider attribute="class" defaultTheme="light" storageKey="botgpt-theme" enableSystem={false}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <TooltipProvider>
            <Toaster />
            <Router />
          </TooltipProvider>
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}

export default App;
