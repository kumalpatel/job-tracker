import { redirect } from "next/navigation"

import { ROUTES } from "@/lib/routes"

/** Where About you used to be: old links still open it. */
export default function Page() {
  redirect(ROUTES.aboutYou)
}
