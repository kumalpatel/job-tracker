import { SearchX } from "lucide-react"
import Link from "next/link"

import { buttonVariants } from "@/components/ui/button"
import { ROUTES } from "@/lib/routes"
import { cn } from "@/lib/utils"

import { StatusPage } from "./status-page"
import { press } from "./styles"

export function NotFoundView({ what = "page" }: { what?: "page" | "job" }) {
  return (
    <StatusPage
      icon={SearchX}
      title={what === "job" ? "We couldn't find that job" : "We couldn't find that page"}
      actions={
        <Link href={ROUTES.home} className={cn(buttonVariants({ variant: "outline", size: "lg" }), press)}>
          Back to Home
        </Link>
      }
    >
      {what === "job" ? "The link may be old, or the job was removed. Search still finds every job you have." : "The link may be old or mistyped, or the job it pointed to was removed."}
    </StatusPage>
  )
}
