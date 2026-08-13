import { apiClient } from "@/services/api/client"
import type { User } from "@/types/user"

export const UserService = {
  async getCurrent(): Promise<User> {
    return apiClient.get<User>("/auth/me")
  },
}
