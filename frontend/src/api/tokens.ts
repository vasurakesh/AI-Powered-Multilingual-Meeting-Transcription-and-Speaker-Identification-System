// The access token lives in memory only; the refresh token is kept in
// localStorage so a page reload on a conference-room PC keeps the session.
const REFRESH_KEY = 'meetscribe.refresh'

let accessToken: string | null = null

export const tokens = {
  getAccess: () => accessToken,
  setAccess: (token: string | null) => {
    accessToken = token
  },
  getRefresh: () => localStorage.getItem(REFRESH_KEY),
  setRefresh: (token: string | null) => {
    if (token) localStorage.setItem(REFRESH_KEY, token)
    else localStorage.removeItem(REFRESH_KEY)
  },
  clear: () => {
    accessToken = null
    localStorage.removeItem(REFRESH_KEY)
  },
}
