import { Link, useLocation } from "wouter";
import { motion } from "framer-motion";
import { Bot, ArrowRight, Github } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ThemeToggle } from "@/components/theme-toggle";

export default function Signup() {
  const [, setLocation] = useLocation();

  const handleSignup = (e: React.FormEvent) => {
    e.preventDefault();
    setLocation("/app/widget"); // Mock login redirect
  };

  return (
    <div className="min-h-screen bg-background flex flex-col justify-center py-12 sm:px-6 lg:px-8 relative overflow-hidden">
      <div className="fixed top-4 right-4 z-20">
        <ThemeToggle />
      </div>
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[300px] bg-primary/10 blur-[120px] rounded-full opacity-50 pointer-events-none" />

      <div className="sm:mx-auto sm:w-full sm:max-w-md z-10">
        <Link href="/">
          <div className="flex justify-center items-center gap-2 cursor-pointer mb-6">
            <div className="w-10 h-10 rounded-xl bg-primary flex items-center justify-center">
              <Bot className="w-6 h-6 text-primary-foreground" />
            </div>
          </div>
        </Link>
        <h2 className="mt-2 text-center text-3xl font-semibold tracking-tight text-foreground">
          Create an account
        </h2>
        <p className="mt-2 text-center text-sm text-muted-foreground">
          Start building your AI agent for free
        </p>
      </div>

      <motion.div 
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="mt-8 sm:mx-auto sm:w-full sm:max-w-md z-10"
      >
        <div className="glass-card py-8 px-4 shadow-2xl sm:rounded-2xl sm:px-10 border-white/10">
          
          <Button variant="outline" className="w-full mb-6 bg-white/5 border-white/10 hover:bg-white/10 h-11 rounded-lg">
            <Github className="w-5 h-5 mr-2" />
            Sign up with GitHub
          </Button>

          <div className="relative mb-6">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-white/10" />
            </div>
            <div className="relative flex justify-center text-sm">
              <span className="px-2 bg-card text-muted-foreground">Or continue with email</span>
            </div>
          </div>

          <form className="space-y-5" onSubmit={handleSignup}>
            <div>
              <Label htmlFor="name" className="text-muted-foreground">Full Name</Label>
              <div className="mt-1">
                <Input 
                  id="name" 
                  name="name" 
                  type="text" 
                  required 
                  className="bg-black/50 border-white/10 h-11 rounded-lg focus-visible:ring-primary/50"
                  placeholder="John Doe"
                />
              </div>
            </div>

            <div>
              <Label htmlFor="email" className="text-muted-foreground">Email address</Label>
              <div className="mt-1">
                <Input 
                  id="email" 
                  name="email" 
                  type="email" 
                  autoComplete="email" 
                  required 
                  className="bg-black/50 border-white/10 h-11 rounded-lg focus-visible:ring-primary/50"
                  placeholder="you@company.com"
                />
              </div>
            </div>

            <div>
              <Label htmlFor="password" className="text-muted-foreground">Password</Label>
              <div className="mt-1">
                <Input 
                  id="password" 
                  name="password" 
                  type="password" 
                  required 
                  className="bg-black/50 border-white/10 h-11 rounded-lg focus-visible:ring-primary/50"
                  placeholder="••••••••"
                />
              </div>
            </div>

            <div>
              <Button type="submit" className="w-full h-11 rounded-lg text-base group">
                Create Account
                <ArrowRight className="w-4 h-4 ml-2 opacity-50 group-hover:opacity-100 group-hover:translate-x-1 transition-all" />
              </Button>
            </div>
          </form>

          <div className="mt-6 text-center text-sm">
            <span className="text-muted-foreground">Already have an account? </span>
            <Link href="/login" className="font-medium text-primary hover:text-primary/80 transition-colors">
              Sign in
            </Link>
          </div>
        </div>
      </motion.div>
    </div>
  );
}