import { Alert, Button, Paper, Stack, TextField, Typography } from '@mui/material'
import { useState, type FormEvent } from 'react'
import { authApi } from '../api/auth'
import { errorMessage } from '../api/client'
import { useAuth } from '../auth/AuthContext'

export default function ProfilePage() {
  const { user, setUser } = useAuth()
  const [profile, setProfile] = useState({
    first_name: user?.first_name ?? '',
    last_name: user?.last_name ?? '',
    email: user?.email ?? '',
  })
  const [passwords, setPasswords] = useState({ current: '', next: '', confirm: '' })
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  async function saveProfile(event: FormEvent) {
    event.preventDefault()
    try {
      setUser(await authApi.updateMe(profile))
      setMessage({ type: 'success', text: 'Profile updated.' })
    } catch (err) {
      setMessage({ type: 'error', text: errorMessage(err) })
    }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault()
    if (passwords.next !== passwords.confirm) {
      setMessage({ type: 'error', text: 'New passwords do not match.' })
      return
    }
    try {
      await authApi.changePassword(passwords.current, passwords.next)
      setPasswords({ current: '', next: '', confirm: '' })
      setMessage({ type: 'success', text: 'Password changed.' })
    } catch (err) {
      setMessage({ type: 'error', text: errorMessage(err) })
    }
  }

  return (
    <Stack spacing={3} sx={{ maxWidth: 640 }}>
      <Typography variant="h5">Profile</Typography>
      {message && (
        <Alert severity={message.type} onClose={() => setMessage(null)} sx={{ whiteSpace: 'pre-line' }}>
          {message.text}
        </Alert>
      )}
      <Paper sx={{ p: 3 }}>
        <Stack component="form" spacing={2} onSubmit={saveProfile}>
          <Typography variant="h6">Details</Typography>
          <TextField label="Username" value={user?.username ?? ''} disabled />
          <Stack direction="row" spacing={2}>
            <TextField label="First name" value={profile.first_name} onChange={(e) => setProfile({ ...profile, first_name: e.target.value })} fullWidth />
            <TextField label="Last name" value={profile.last_name} onChange={(e) => setProfile({ ...profile, last_name: e.target.value })} fullWidth />
          </Stack>
          <TextField label="Email" type="email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} />
          <Button type="submit" variant="contained" sx={{ alignSelf: 'flex-start' }}>
            Save details
          </Button>
        </Stack>
      </Paper>
      <Paper sx={{ p: 3 }}>
        <Stack component="form" spacing={2} onSubmit={changePassword}>
          <Typography variant="h6">Change password</Typography>
          <TextField label="Current password" type="password" autoComplete="current-password" value={passwords.current} onChange={(e) => setPasswords({ ...passwords, current: e.target.value })} required />
          <TextField label="New password" type="password" autoComplete="new-password" value={passwords.next} onChange={(e) => setPasswords({ ...passwords, next: e.target.value })} required />
          <TextField label="Confirm new password" type="password" autoComplete="new-password" value={passwords.confirm} onChange={(e) => setPasswords({ ...passwords, confirm: e.target.value })} required />
          <Button type="submit" variant="outlined" sx={{ alignSelf: 'flex-start' }}>
            Change password
          </Button>
        </Stack>
      </Paper>
    </Stack>
  )
}
