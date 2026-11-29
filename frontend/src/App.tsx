import { BrowserRouter, Route, Routes } from "react-router-dom";

import { ToastProvider } from "@/components/Toast";
import { HealthProvider } from "@/hooks/useHealth";
import { AppShell } from "@/layouts/AppShell";
import { AgentBlueprintPage } from "@/pages/AgentBlueprintPage";
import { AgentsPage } from "@/pages/AgentsPage";
import { EvaluationPage } from "@/pages/EvaluationPage";
import { GroundabilityPage } from "@/pages/GroundabilityPage";
import { NewAgentPage } from "@/pages/NewAgentPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { OptimizationPage } from "@/pages/OptimizationPage";
import { PlaygroundPage } from "@/pages/PlaygroundPage";
import { RunPage } from "@/pages/RunPage";
import { RunsPage } from "@/pages/RunsPage";
import { SystemStatusPage } from "@/pages/SystemStatusPage";

export default function App() {
  return (
    <HealthProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<AppShell />}>
              <Route index element={<SystemStatusPage />} />
              <Route path="new" element={<NewAgentPage />} />
              <Route path="runs" element={<RunsPage />} />
              <Route path="runs/:runId" element={<RunPage />} />
              <Route path="runs/:runId/groundability" element={<GroundabilityPage />} />
              <Route path="runs/:runId/evaluation" element={<EvaluationPage />} />
              <Route path="runs/:runId/optimization" element={<OptimizationPage />} />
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
