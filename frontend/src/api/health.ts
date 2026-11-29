import { useQuery } from '@tanstack/react-query'
import { apiGet } from './client'

export interface Health {
  status: 'ok'
  database: 'ok' | 'unavailable'
}

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: () => apiGet<Health>('/health'),
    retry: false,
  })
}
