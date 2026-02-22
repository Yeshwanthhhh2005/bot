import { Switch, Route } from "wouter";
import { queryClient } from "./lib/queryClient";
import { QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import NotFound from "@/pages/not-found";

// Pages
import Landing from "@/pages/landing";
import Login from "@/pages/auth/login";
import Signup from "@/pages/auth/signup";

// Dashboard Pages
import DashboardLayout from "@/components/layouts/DashboardLayout";
import EmbedWidget from "@/pages/dashboard/embed";
import FileUpload from "@/pages/dashboard/upload";
import Analytics from "@/pages/dashboard/analytics";
import Performance from "@/pages/dashboard/performance";
import Customization from "@/pages/dashboard/customization";
import Settings from "@/pages/dashboard/settings";

function Router() {
  return (
    <Switch>
      <Route path="/" component={Landing} />
      <Route path="/login" component={Login} />
      <Route path="/signup" component={Signup} />
      
      {/* Dashboard Routes wrapped in DashboardLayout */}
      <Route path="/app/*">
        <DashboardLayout>
          <Switch>
            <Route path="/app/widget" component={EmbedWidget} />
            <Route path="/app/upload" component={FileUpload} />
            <Route path="/app/analytics" component={Analytics} />
            <Route path="/app/performance" component={Performance} />
            <Route path="/app/customization" component={Customization} />
            <Route path="/app/settings" component={Settings} />
            
            {/* Default redirect to widget */}
            <Route component={EmbedWidget} />
          </Switch>
        </DashboardLayout>
      </Route>

      <Route component={NotFound} />
    </Switch>
  );
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <Toaster />
        <Router />
      </TooltipProvider>
    </QueryClientProvider>
  );
}

export default App;
