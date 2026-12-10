import { Button, Stack, Typography } from '@mui/material'
import { Link } from 'react-router-dom'

export default function NotFoundPage() {
  return (
    <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
      <Typography variant="h5">Page not found</Typography>
      <Button component={Link} to="/" variant="outlined">
        Back to dashboard
      </Button>
    </Stack>
  )
}
