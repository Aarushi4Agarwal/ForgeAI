import { lazy, type ComponentType } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { ToastProvider } from "@/components/Toast";
import { HealthProvider } from "@/hooks/useHealth";
import { AppShell } from "@/layouts/AppShell";
import { AgentBlueprintPage } from "@/pages/AgentBlueprintPage";
import { AgentsPage } from "@/pages/AgentsPage";
import { GroundabilityPage } from "@/pages/GroundabilityPage";
import { NewAgentPage } from "@/pages/NewAgentPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { RunPage } from "@/pages/RunPage";
import { RunsPage } from "@/pages/RunsPage";
import { SystemStatusPage } from "@/pages/SystemStatusPage";

// Chart-heavy screens load on demand, keeping Recharts out of the initial bundle.
const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(() => load().then((m) => ({ default: m[name] })));
const DashboardPage = page(() => import("@/pages/DashboardPage"), "DashboardPage");
const EvaluationPage = page(() => import("@/pages/EvaluationPage"), "EvaluationPage");
const OptimizationPage = page(() => import("@/pages/OptimizationPage"), "OptimizationPage");
const PlaygroundPage = page(() => import("@/pages/PlaygroundPage"), "PlaygroundPage");
const ReportPage = page(() => import("@/pages/ReportPage"), "ReportPage");

export default function App() {
  return (
    <HealthProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<AppShell />}>
              <Route index element={<DashboardPage />} />
              <Route path="system" element={<SystemStatusPage />} />
              <Route path="new" element={<NewAgentPage />} />
              <Route path="runs" element={<RunsPage />} />
              <Route path="runs/:runId" element={<RunPage />} />
              <Route path="runs/:runId/groundability" element={<GroundabilityPage />} />
              <Route path="runs/:runId/evaluation" element={<EvaluationPage />} />
              <Route path="runs/:runId/optimization" element={<OptimizationPage />} />
              <Route path="runs/:runId/report" element={<ReportPage />} />
              <Route path="agents" element={<AgentsPage />} />
              <Route path="agents/:agentId" element={<AgentBlueprintPage />} />
              <Route path="agents/:agentId/playground" element={<PlaygroundPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </HealthProvider>
  );
}
