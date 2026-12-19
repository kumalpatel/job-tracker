import { NotFoundView } from "@/components/app/not-found-view"

/** notFound() inside the app (e.g. /job/<unknown id>), shown inside the shell. */
export default function NotFound() {
  return <NotFoundView what="job" />
}
