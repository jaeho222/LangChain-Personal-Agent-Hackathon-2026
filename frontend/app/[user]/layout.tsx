import { notFound } from "next/navigation";
import Live from "@/components/Live";
import Nav from "@/components/Nav";
import { fromApi, type Desk, type Persona } from "@/lib/api";

export default async function UserLayout({ children, params }: LayoutProps<"/[user]">) {
  const { user } = await params;
  const [people, desk] = await Promise.all([fromApi<Persona[]>("/users"), fromApi<Desk>(`/users/${user}/desk`)]);
  if (!people || !desk) notFound();
  const items = desk.runs.map((r) => ({
    id: r.id,
    status: r.status,
    decision: r.decision,
    type: r.event_type,
    title: r.posting.title,
  }));
  return (
    <>
      <Nav people={people} user={user} />
      <Live key={user} user={user} items={items} />
      {children}
    </>
  );
}
