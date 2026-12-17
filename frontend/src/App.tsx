import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAuth } from './auth/RequireAuth'
import { AppLayout } from './layout/AppLayout'
import AnalyticsPage from './pages/AnalyticsPage'
import DashboardPage from './pages/DashboardPage'
import DictationPage from './pages/DictationPage'
import LoginPage from './pages/LoginPage'
import MeetingLivePage from './pages/MeetingLivePage'
import MeetingsPage from './pages/MeetingsPage'
import MinutesPage from './pages/MinutesPage'
import SystemPage from './pages/SystemPage'
import NotFoundPage from './pages/NotFoundPage'
import ProfilePage from './pages/ProfilePage'
import UploadPage from './pages/UploadPage'
import UsersPage from './pages/UsersPage'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route index element={<DashboardPage />} />
        <Route path="meetings" element={<MeetingsPage />} />
        <Route path="upload" element={<UploadPage />} />
        <Route path="dictation" element={<DictationPage />} />
        <Route path="dictation/:meetingId" element={<DictationPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="meetings/:meetingId" element={<MeetingLivePage />} />
        <Route path="meetings/:meetingId/minutes" element={<MinutesPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route
          path="users"
          element={
            <RequireAuth adminOnly>
              <UsersPage />
            </RequireAuth>
          }
        />
        <Route
          path="system"
          element={
            <RequireAuth adminOnly>
              <SystemPage />
            </RequireAuth>
          }
        />
        <Route path="home" element={<Navigate to="/" replace />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
