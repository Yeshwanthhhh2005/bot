import { motion } from "framer-motion";
import { 
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, AreaChart, Area
} from "recharts";
import { MessageSquare, ThumbsUp, Clock, Users } from "lucide-react";

const DATA = [
  { name: 'Mon', queries: 400, resolved: 380 },
  { name: 'Tue', queries: 300, resolved: 280 },
  { name: 'Wed', queries: 550, resolved: 510 },
  { name: 'Thu', queries: 450, resolved: 420 },
  { name: 'Fri', queries: 700, resolved: 650 },
  { name: 'Sat', queries: 600, resolved: 580 },
  { name: 'Sun', queries: 800, resolved: 760 },
];

export default function Analytics() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-6xl"
    >
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Query Analytics</h1>
          <p className="text-muted-foreground mt-2">
            Monitor chatbot performance and user engagement in real-time.
          </p>
        </div>
        <select className="bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary/50">
          <option>Last 7 days</option>
          <option>Last 30 days</option>
          <option>This month</option>
        </select>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: "Total Queries", value: "3,800", change: "+12.5%", icon: MessageSquare, positive: true },
          { label: "Response Accuracy", value: "94.2%", change: "+2.1%", icon: ThumbsUp, positive: true },
          { label: "Avg. Response Time", value: "0.8s", change: "-0.2s", icon: Clock, positive: true },
          { label: "Active Users", value: "1,240", change: "+5.4%", icon: Users, positive: true },
        ].map((stat, i) => (
          <div key={i} className="glass-card p-6 rounded-2xl border-white/5 relative overflow-hidden group hover:border-white/10 transition-colors">
            <div className="absolute top-0 right-0 w-32 h-32 bg-primary/5 blur-3xl -mr-10 -mt-10 rounded-full" />
            <div className="flex justify-between items-start mb-4">
              <div className="w-10 h-10 rounded-xl bg-white/5 flex items-center justify-center">
                <stat.icon className="w-5 h-5 text-muted-foreground" />
              </div>
              <span className={`text-xs font-medium px-2 py-1 rounded-full ${stat.positive ? "bg-green-500/10 text-green-500" : "bg-red-500/10 text-red-500"}`}>
                {stat.change}
              </span>
            </div>
            <h4 className="text-muted-foreground text-sm mb-1">{stat.label}</h4>
            <div className="text-3xl font-semibold tracking-tight">{stat.value}</div>
          </div>
        ))}
      </div>

      {/* Charts */}
      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 glass-card rounded-2xl border-white/5 p-6 h-[400px] flex flex-col">
          <h3 className="font-medium text-lg mb-6">Query Volume</h3>
          <div className="flex-1 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={DATA}>
                <defs>
                  <linearGradient id="colorQueries" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.3}/>
                    <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0}/>
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                <XAxis dataKey="name" stroke="rgba(255,255,255,0.3)" fontSize={12} tickLine={false} axisLine={false} />
                <YAxis stroke="rgba(255,255,255,0.3)" fontSize={12} tickLine={false} axisLine={false} />
                <Tooltip 
                  contentStyle={{ backgroundColor: 'rgba(0,0,0,0.8)', borderColor: 'rgba(255,255,255,0.1)', borderRadius: '8px' }}
                  itemStyle={{ color: '#fff' }}
                />
                <Area type="monotone" dataKey="queries" stroke="hsl(var(--primary))" strokeWidth={2} fillOpacity={1} fill="url(#colorQueries)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="glass-card rounded-2xl border-white/5 p-6 flex flex-col">
          <h3 className="font-medium text-lg mb-6">Top Topics</h3>
          <div className="space-y-6">
            {[
              { topic: "Pricing & Plans", value: 45 },
              { topic: "API Integration", value: 25 },
              { topic: "Account Setup", value: 15 },
              { topic: "Billing Issues", value: 10 },
              { topic: "Other", value: 5 },
            ].map((item, i) => (
              <div key={i}>
                <div className="flex justify-between text-sm mb-2">
                  <span className="text-muted-foreground">{item.topic}</span>
                  <span className="font-medium">{item.value}%</span>
                </div>
                <div className="w-full h-2 bg-white/5 rounded-full overflow-hidden">
                  <div className="h-full bg-primary/80 rounded-full" style={{ width: `${item.value}%` }} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </motion.div>
  );
}