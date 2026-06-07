import { Route, Router, Switch, useLocation } from "wouter";
import { useEffect } from "react";
import { useAuth } from "@/hooks/useAuth";
import Login from "@/pages/Login";
import Overview from "@/pages/Overview";
import Users from "@/pages/Users";
import UserDetail from "@/pages/UserDetail";
import Subscriptions from "@/pages/Subscriptions";
import Analytics from "@/pages/Analytics";
import Reviews from "@/pages/Reviews";
import Complaints from "@/pages/Complaints";
import ComplaintDetail from "@/pages/ComplaintDetail";
import CustomPlans from "@/pages/CustomPlans";
import LlmUsage from "@/pages/LlmUsage";
import Database from "@/pages/Database";
import Marketing from "@/pages/Marketing";
import Pricing from "@/pages/Pricing";
import Notifications from "@/pages/Notifications";
import Settings from "@/pages/Settings";
import AuditLogs from "@/pages/AuditLogs";
import NotFound from "@/pages/NotFound";

export default function App() {
  const { user, loading } = useAuth();
  const [location, setLocation] = useLocation();

  useEffect(() => {
    if (!loading && !user && location !== "/login") {
      setLocation("/login");
    }
    if (!loading && user && location === "/login") {
      setLocation("/");
    }
  }, [user, loading, location, setLocation]);

  if (loading) {
    return (
      <div className="flex h-screen w-screen items-center justify-center">
        <div className="h-6 w-6 rounded-full border-2 border-muted-foreground border-t-foreground animate-spin" />
      </div>
    );
  }

  if (!user) {
    return (
      <Router>
        <Switch>
          <Route path="/login" component={Login} />
          <Route component={Login} />
        </Switch>
      </Router>
    );
  }

  return (
    <Router>
      <Switch>
        <Route path="/" component={Overview} />
        <Route path="/users" component={Users} />
        <Route path="/users/:id" component={UserDetail} />
        <Route path="/subscriptions" component={Subscriptions} />
        <Route path="/pricing" component={Pricing} />
        <Route path="/analytics" component={Analytics} />
        <Route path="/reviews" component={Reviews} />
        <Route path="/complaints" component={Complaints} />
        <Route path="/complaints/:id" component={ComplaintDetail} />
        <Route path="/custom-plans" component={CustomPlans} />
        <Route path="/llm-usage" component={LlmUsage} />
        <Route path="/database" component={Database} />
        <Route path="/marketing" component={Marketing} />
        <Route path="/notifications" component={Notifications} />
        <Route path="/settings" component={Settings} />
        <Route path="/audit" component={AuditLogs} />
        <Route component={NotFound} />
      </Switch>
    </Router>
  );
}
