import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { Suspense } from "react"

import { JobPage } from "@/components/pages/job-page"
import { getJob } from "@/lib/data"

/** Route params may arrive percent-encoded; a malformed one just won't match a job. */
function decodeId(raw: string) {
  try {
    return decodeURIComponent(raw)
  } catch {
    return raw
  }
}

export async function generateMetadata({ params }: PageProps<"/job/[id]">): Promise<Metadata> {
  const job = await getJob(decodeId((await params).id))
  return { title: job ? `${job.title} at ${job.company}` : "Job not found" }
}

export default function Page({ params }: PageProps<"/job/[id]">) {
  // The id is only known per request, so reading it sits inside Suspense.
  return (
    <Suspense>
      <JobById params={params} />
    </Suspense>
  )
}

async function JobById({ params }: Pick<PageProps<"/job/[id]">, "params">) {
  const id = decodeId((await params).id)
  if (!(await getJob(id))) notFound()
  return <JobPage id={id} />
}
