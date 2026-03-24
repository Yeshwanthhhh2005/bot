import { useEffect } from "react";
import { Switch, Route, useLocation } from "wouter";
import { ThemeProvider } from "next-themes";
import { queryClient } from "./lib/queryClient";
import { QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import NotFound from "@/pages/not-found";
import { AuthProvider } from "@/hooks/useAuth";
import { ProtectedRoute } from "@/components/ProtectedRoute";

function RedirectToWidget() {
  const [, setLocation] = useLocation();
  useEffect(() => {
    setLocation("/app/widget");
  }, [setLocation]);
  return null;
}

// Pages
import Landing from "@/pages/landing";
import Pricing from "@/pages/pricing";
import Login from "@/pages/auth/login";
import Signup from "@/pages/auth/signup";

// Dashboard Pages
import DashboardLayout from "@/components/layouts/DashboardLayout";
import EmbedWidget from "@/pages/dashboard/embed";
import FileUpload from "@/pages/dashboard/upload";
import Analytics from "@/pages/dashboard/analytics";
import Performance from "@/pages/dashboard/performance";
import Customization from "@/pages/dashboard/customization";
import Behavior from "@/pages/dashboard/behavior";
import Settings from "@/pages/dashboard/settings";
import DashboardPricing from "@/pages/dashboard/pricing";
import Conversations from "@/pages/dashboard/conversations";
import ApiKeys from "@/pages/dashboard/api-keys";

function Router() {
  return (
    <Switch>
      <Route path="/" component={Landing} />
      <Route path="/pricing" component={Pricing} />
      <Route path="/login" component={Login} />
      <Route path="/signup" component={Signup} />

      {/* Dashboard Routes — protected, require valid JWT */}
      <Route path="/app/*">
        <ProtectedRoute>
          <DashboardLayout>
            <Switch>
              <Route path="/app/widget" component={EmbedWidget} />
              <Route path="/app/upload" component={FileUpload} />
              <Route path="/app/analytics" component={Analytics} />
              <Route path="/app/conversations" component={Conversations} />
              <Route path="/app/performance" component={Performance} />
              <Route path="/app/customization" component={Customization} />
              <Route path="/app/behavior" component={Behavior} />
              <Route path="/app/api-keys" component={ApiKeys} />
              <Route path="/app/settings" component={Settings} />
              <Route path="/app/pricing" component={DashboardPricing} />
              <Route path="/app" component={RedirectToWidget} />
              <Route component={EmbedWidget} />
            </Switch>
          </DashboardLayout>
        </ProtectedRoute>
      </Route>

      <Route component={NotFound} />
    </Switch>
  );
}

function App() {
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" storageKey="botgpt-theme" enableSystem={false}>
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
