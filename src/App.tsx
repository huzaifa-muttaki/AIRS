import { HashRouter, Routes, Route } from "react-router-dom"

import { AppProviders } from "@/app/providers/AppProviders"
import Landing from "@/pages/Landing"
import Login from "@/pages/Login"
import Dashboard from "@/pages/Dashboard"
import UploadProject from "@/pages/UploadProject"
import AnalysisProgress from "@/pages/AnalysisProgress"
import ReadinessReport from "@/pages/ReadinessReport"
import DetailedMetrics from "@/pages/DetailedMetrics"
import ProjectHistory from "@/pages/ProjectHistory"
import Settings from "@/pages/Settings"

function App() {
  return (
    <AppProviders>
      <HashRouter>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/upload" element={<UploadProject />} />
          <Route path="/analysis/:jobId" element={<AnalysisProgress />} />
          <Route path="/report" element={<ReadinessReport />} />
          <Route path="/metrics" element={<DetailedMetrics />} />
          <Route path="/history" element={<ProjectHistory />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </HashRouter>
    </AppProviders>
  )
}

export default App
