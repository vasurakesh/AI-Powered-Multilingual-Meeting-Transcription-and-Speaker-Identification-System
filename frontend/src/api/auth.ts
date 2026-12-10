import { api } from './client'
import type { LoginResponse, User } from './types'

export const authApi = {
  login: (username: string, password: string) =>
    api.post<LoginResponse>('/auth/login/', { username, password }).then((r) => r.data),
  logout: (refresh: string) => api.post('/auth/logout/', { refresh }),
  me: () => api.get<User>('/auth/me/').then((r) => r.data),
  updateMe: (data: Partial<Pick<User, 'first_name' | 'last_name' | 'email'>>) =>
    api.patch<User>('/auth/me/', data).then((r) => r.data),
  changePassword: (current_password: string, new_password: string) =>
    api.post('/auth/change-password/', { current_password, new_password }),
}
