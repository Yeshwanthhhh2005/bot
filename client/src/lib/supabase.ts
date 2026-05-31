import { createClient } from "@supabase/supabase-js";

const supabaseUrl = import.meta.env.VITE_SUPABASE_URL as string;
const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY as string;

export const supabase = createClient(supabaseUrl, supabaseAnonKey, {
  auth: {
    // Keep the user signed in across refreshes / tabs.
    persistSession: true,
    autoRefreshToken: true,
    // Parse the OAuth callback (Google/GitHub) from the URL on return so the
    // session is established automatically on the redirect page.
    detectSessionInUrl: true,
    flowType: "pkce",
  },
});
