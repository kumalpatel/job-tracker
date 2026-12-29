import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { Suspense } from "react"

import { JobPage } from "@/components/pages/job-page"
import { getApplication, getJob, getJobEmails, getOutreach, getPeopleNear, getTailored } from "@/lib/data"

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
  // The id and the database are only read per request, so they sit inside Suspense.
  return (
    <Suspense>
      <JobById params={params} />
    </Suspense>
  )
}

async function JobById({ params }: Pick<PageProps<"/job/[id]">, "params">) {
  const id = decodeId((await params).id)
  // proxy.ts already answers unknown ids with a 404 before rendering; this covers the rest.
  const [job, tailored, emails, outreach, application, people] = await Promise.all([getJob(id), getTailored(id), getJobEmails(id), getOutreach(id), getApplication(id), getPeopleNear(id)])
  if (!job) notFound()
  return <JobPage id={id} about={job.about} tailored={tailored} emails={emails} outreach={outreach ?? undefined} application={application} people={people} />
}
