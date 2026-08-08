import type { User } from "@/types/user"

const currentUser: User = {
  id: "user-1",
  name: "Abdul Basith",
  initials: "AM",
  email: "abdulbasith.muttaki@gmail.com",
  role: "Lead Engineer",
}

export const usersStore = {
  getCurrent(): User {
    return currentUser
  },
}
