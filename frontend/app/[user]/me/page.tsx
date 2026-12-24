import type { Metadata } from "next";
import { notFound } from "next/navigation";
import ProfileForm from "@/components/ProfileForm";
import { fromApi, type Profile } from "@/lib/api";

export const metadata: Metadata = { title: "내 정보" };

export default async function Me({ params }: PageProps<"/[user]/me">) {
  const { user } = await params;
  const profile = await fromApi<Profile>(`/users/${user}/profile`);
  if (!profile) notFound();
  return (
    <main className="mx-auto max-w-[760px] px-4 pt-8">
      <h1 className="text-[24px] font-bold">{profile.name}님의 정보</h1>
      <p className="mt-1 mb-8 text-mute">러비는 여기 적힌 것만 보고 판단해요. 모르는 것은 지어내지 않고 물어봐요.</p>
      <ProfileForm profile={profile} />
    </main>
  );
}
