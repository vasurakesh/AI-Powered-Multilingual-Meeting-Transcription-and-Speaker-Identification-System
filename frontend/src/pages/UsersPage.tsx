import AddIcon from '@mui/icons-material/Add'
import BlockIcon from '@mui/icons-material/Block'
import KeyIcon from '@mui/icons-material/KeyOutlined'
import {
  Alert,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  MenuItem,
  Paper,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { errorMessage } from '../api/client'
import type { Role, User } from '../api/types'
import { usersApi, type UserCreateInput } from '../api/users'
import { useAuth } from '../auth/AuthContext'
import { formatDateTime } from '../lib/format'

const EMPTY: UserCreateInput = { username: '', email: '', first_name: '', last_name: '', role: 'user', password: '' }

function CreateUserDialog({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState<string | null>(null)
  const set = (key: keyof UserCreateInput, value: string) => setForm((f) => ({ ...f, [key]: value }))

  async function submit(event: FormEvent) {
    event.preventDefault()
    try {
      await usersApi.create(form)
      onCreated()
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <form onSubmit={submit}>
        <DialogTitle>Add user</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error" sx={{ whiteSpace: 'pre-line' }}>{error}</Alert>}
            <TextField label="Username" value={form.username} onChange={(e) => set('username', e.target.value)} required />
            <TextField label="Email" type="email" value={form.email} onChange={(e) => set('email', e.target.value)} required />
            <Stack direction="row" spacing={2}>
              <TextField label="First name" value={form.first_name} onChange={(e) => set('first_name', e.target.value)} fullWidth />
              <TextField label="Last name" value={form.last_name} onChange={(e) => set('last_name', e.target.value)} fullWidth />
            </Stack>
            <TextField select label="Role" value={form.role} onChange={(e) => set('role', e.target.value)}>
              <MenuItem value="user">User</MenuItem>
              <MenuItem value="admin">Administrator</MenuItem>
            </TextField>
            <TextField
              label="Initial password"
              type="password"
              value={form.password}
              onChange={(e) => set('password', e.target.value)}
              helperText="At least 10 characters; not a common password."
              autoComplete="new-password"
              required
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained">
            Create
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

export default function UsersPage() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState<User[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const load = useCallback(() => {
    usersApi
      .list()
      .then((d) => setUsers(d.results))
      .catch((err) => setError(errorMessage(err)))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function run(action: () => Promise<unknown>, success: string) {
    setError(null)
    try {
      await action()
      setNotice(success)
      load()
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <Stack spacing={3}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="h5">User management</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setCreating(true)}>
          Add user
        </Button>
      </Stack>
      {error && <Alert severity="error" onClose={() => setError(null)} sx={{ whiteSpace: 'pre-line' }}>{error}</Alert>}
      {notice && <Alert severity="success" onClose={() => setNotice(null)}>{notice}</Alert>}
      <Paper>
        <TableContainer>
          <Table>
            <TableHead>
              <TableRow>
                <TableCell>Username</TableCell>
                <TableCell>Name</TableCell>
                <TableCell>Email</TableCell>
                <TableCell>Role</TableCell>
                <TableCell>Status</TableCell>
                <TableCell>Last login</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {users.map((u) => {
                const self = u.id === me?.id
                return (
                  <TableRow key={u.id} hover>
                    <TableCell>{u.username}</TableCell>
                    <TableCell>{[u.first_name, u.last_name].filter(Boolean).join(' ') || '—'}</TableCell>
                    <TableCell>{u.email}</TableCell>
                    <TableCell>
                      <Select
                        size="small"
                        value={u.role}
                        disabled={self}
                        onChange={(e) =>
                          run(() => usersApi.update(u.id, { role: e.target.value as Role }), `Updated role for ${u.username}.`)
                        }
                      >
                        <MenuItem value="user">User</MenuItem>
                        <MenuItem value="admin">Administrator</MenuItem>
                      </Select>
                    </TableCell>
                    <TableCell>
                      {u.is_active ? (
                        <Chip size="small" label="Active" color="success" variant="outlined" />
                      ) : (
                        <Chip
                          size="small"
                          label="Inactive — click to reactivate"
                          variant="outlined"
                          onClick={() => run(() => usersApi.update(u.id, { is_active: true }), `Reactivated ${u.username}.`)}
                        />
                      )}
                    </TableCell>
                    <TableCell>{formatDateTime(u.last_login)}</TableCell>
                    <TableCell align="right">
                      <Tooltip title="Reset password">
                        <IconButton
                          aria-label="Reset password"
                          onClick={() => {
                            const pw = window.prompt(`New password for ${u.username}`)
                            if (pw) void run(() => usersApi.setPassword(u.id, pw), `Password reset for ${u.username}.`)
                          }}
                        >
                          <KeyIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                      {u.is_active && !self && (
                        <Tooltip title="Deactivate">
                          <IconButton
                            aria-label="Deactivate user"
                            onClick={() => {
                              if (window.confirm(`Deactivate ${u.username}? They will no longer be able to sign in.`))
                                void run(() => usersApi.deactivate(u.id), `Deactivated ${u.username}.`)
                            }}
                          >
                            <BlockIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </TableContainer>
      </Paper>
      {creating && (
        <CreateUserDialog
          onClose={() => setCreating(false)}
          onCreated={() => {
            setCreating(false)
            setNotice('User created.')
            load()
          }}
        />
      )}
    </Stack>
  )
}
