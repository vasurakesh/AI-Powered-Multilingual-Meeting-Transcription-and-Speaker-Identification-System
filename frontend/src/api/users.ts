import { api } from './client'
import type { Paginated, Role, User } from './types'

export interface UserCreateInput {
  username: string
  email: string
  first_name: string
  last_name: string
  role: Role
  password: string
}

export const usersApi = {
  list: (params: { search?: string; page?: number } = {}) =>
    api.get<Paginated<User>>('/auth/users/', { params }).then((r) => r.data),
  create: (data: UserCreateInput) => api.post<User>('/auth/users/', data).then((r) => r.data),
  update: (id: number, data: Partial<User>) => api.patch<User>(`/auth/users/${id}/`, data).then((r) => r.data),
  deactivate: (id: number) => api.delete(`/auth/users/${id}/`),
  setPassword: (id: number, new_password: string) => api.post(`/auth/users/${id}/set-password/`, { new_password }),
}
