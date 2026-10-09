import { redirect } from "next/navigation";

/**
 * The product entry is the student portal. The old generic DeepTutor chat
 * must not be the default entry for students anymore.
 */
export default function RootPage() {
  redirect("/student");
}
