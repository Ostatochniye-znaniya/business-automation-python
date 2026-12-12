import { request } from '@/lib/api';

export interface RoleItem {
  id: number;
  roleName: string;
}

export async function fetchRoles(): Promise<RoleItem[]> {
  return request<RoleItem[]>('/roles');
}
