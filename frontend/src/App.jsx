import { BrowserRouter, Routes, Route } from "react-router-dom";
import { CoordinatorProvider } from "./context/CoordinatorContext";
import Layout from "./components/Layout";
import DashboardPage from "./pages/DashboardPage";
import CreateDrivePage from "./pages/CreateDrivePage";
import AgentMonitorPage from "./pages/AgentMonitorPage";
import EligibilityPage from "./pages/EligibilityPage";
import ApprovalsPage from "./pages/ApprovalsPage";
import ArtifactsPage from "./pages/ArtifactsPage";
import AuditLogsPage from "./pages/AuditLogsPage";

export default function App() {
  return (
    <CoordinatorProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/drives/new" element={<CreateDrivePage />} />
            <Route path="/monitor" element={<AgentMonitorPage />} />
            <Route path="/eligibility" element={<EligibilityPage />} />
            <Route path="/approvals" element={<ApprovalsPage />} />
            <Route path="/artifacts" element={<ArtifactsPage />} />
            <Route path="/logs" element={<AuditLogsPage />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </CoordinatorProvider>
  );
}
