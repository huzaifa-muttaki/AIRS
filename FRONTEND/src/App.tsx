import { HashRouter, Routes, Route } from "react-router-dom"

import { AppProviders } from "@/app/providers/AppProviders"
import { RequireAuth } from "@/components/auth/RequireAuth"
import Landing from "@/pages/Landing"
import Login from "@/pages/Login"
import Register from "@/pages/Register"
import Dashboard from "@/pages/Dashboard"
import UploadProject from "@/pages/UploadProject"
import AnalysisProgress from "@/pages/AnalysisProgress"
import ReadinessReport from "@/pages/ReadinessReport"
import DetailedMetrics from "@/pages/DetailedMetrics"
import ProjectHistory from "@/pages/ProjectHistory"
import Profile from "@/pages/Profile"
import Settings from "@/pages/Settings"
import { ComingSoon } from "@/pages/ComingSoon"

function App() {
  return (
    <AppProviders>
      <HashRouter>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/dashboard" element={<RequireAuth><Dashboard /></RequireAuth>} />
          <Route path="/upload" element={<RequireAuth><UploadProject /></RequireAuth>} />
          <Route path="/analysis/:jobId" element={<RequireAuth><AnalysisProgress /></RequireAuth>} />
          <Route path="/report" element={<RequireAuth><ReadinessReport /></RequireAuth>} />
          <Route path="/metrics" element={<RequireAuth><DetailedMetrics /></RequireAuth>} />
          <Route path="/history" element={<RequireAuth><ProjectHistory /></RequireAuth>} />
          <Route path="/profile" element={<RequireAuth><Profile /></RequireAuth>} />
          <Route path="/settings" element={<RequireAuth><Settings /></RequireAuth>} />
          <Route
            path="/billing"
            element={
              <RequireAuth>
                <ComingSoon title="Billing" description="Billing and subscription management isn't available yet." />
              </RequireAuth>
            }
          />
          <Route
            path="/usage"
            element={
              <RequireAuth>
                <ComingSoon title="Usage" description="Usage metering and analytics aren't available yet." />
              </RequireAuth>
            }
          />
          <Route
            path="/exports"
            element={
              <RequireAuth>
                <ComingSoon title="Data & Exports" description="Exporting reports and data isn't available yet." />
              </RequireAuth>
            }
          />
          <Route
            path="/support"
            element={
              <RequireAuth>
                <ComingSoon title="Help & Support" description="Help and support resources aren't available yet." />
              </RequireAuth>
            }
          />
        </Routes>
      </HashRouter>
    </AppProviders>
  )
}

export default App
