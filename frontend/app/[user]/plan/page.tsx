import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Planner from "@/components/Planner";
import { fromApi, type Desk } from "@/lib/api";

export const metadata: Metadata = { title: "일정" };

export default async function Plan({ params }: PageProps<"/[user]/plan">) {
  const { user } = await params;
  const desk = await fromApi<Desk>(`/users/${user}/desk`);
  if (!desk) notFound();
  return (
    <main className="mx-auto max-w-[1120px] px-4 pt-8">
      <h1 className="mb-5 text-[24px] font-bold">러비의 다이어리</h1>
      <Planner user={user} desk={desk} />
    </main>
  );
}
