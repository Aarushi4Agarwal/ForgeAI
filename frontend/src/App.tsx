import { BrowserRouter, Route, Routes } from "react-router-dom";

import { HealthProvider } from "@/hooks/useHealth";
import { AppShell } from "@/layouts/AppShell";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SystemStatusPage } from "@/pages/SystemStatusPage";

export default function App() {
  return (
    <HealthProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<SystemStatusPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </HealthProvider>
  );
}
