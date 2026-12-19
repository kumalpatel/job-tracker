"use client"

import { TriangleAlert } from "lucide-react"
import Link from "next/link"

import { StatusPage } from "@/components/app/status-page"
import { press } from "@/components/app/styles"
import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** Anything below the root layout that fails, including loading the app's data. */
export default function Error({ retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <StatusPage
      icon={TriangleAlert}
      title="Something went wrong"
      actions={
        <>
          <Button variant="brand" size="lg" onClick={() => retry()} className={press}>
            Try again
          </Button>
          <Link href="/" className={cn(buttonVariants({ variant: "outline", size: "lg" }), press)}>
            Back to Home
          </Link>
        </>
      }
    >
      The page couldn&apos;t load your jobs. Nothing was lost; try again in a moment.
    </StatusPage>
  )
}
