import { BrowserRouter, Route, Routes } from "react-router-dom";

import { ToastProvider } from "@/components/Toast";
import { HealthProvider } from "@/hooks/useHealth";
import { AppShell } from "@/layouts/AppShell";
import { NewAgentPage } from "@/pages/NewAgentPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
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
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </HealthProvider>
  );
}
