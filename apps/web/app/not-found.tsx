import Link from "next/link";
import { PageIntro } from "@/components/ui";

export default function NotFound() {
  return <div className="page"><PageIntro title="Page not found" description="This address may have changed or the content is no longer available." /><Link className="button" href="/">Return home</Link></div>;
}
