import { redirect } from "next/navigation";
import { fromApi, type Persona } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function Root() {
  const people = await fromApi<Persona[]>("/users");
  redirect(`/${(people?.find((p) => p.waiting) ?? people?.[0])?.id ?? "ops"}`);
}
