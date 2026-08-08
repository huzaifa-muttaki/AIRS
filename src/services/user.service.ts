import { usersStore } from "@/services/mock/users.mock"
import { mockDelay } from "@/services/mock/utils"
import type { User } from "@/types/user"

export const UserService = {
  async getCurrent(): Promise<User> {
    return mockDelay(usersStore.getCurrent(), 150)
  },
}
