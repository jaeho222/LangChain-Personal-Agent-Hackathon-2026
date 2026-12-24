"use client";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main className="mx-auto max-w-[1120px] px-4 py-16">
      <h1 className="text-[24px] font-bold">화면을 불러오지 못했어요</h1>
      <p className="mt-2 text-mute">러비 서버가 켜지는 중이거나 멈춰 있을 수 있어요. 잠시 후 다시 불러와 주세요.</p>
      <button className="btn mt-5" onClick={reset}>
        다시 불러오기
      </button>
    </main>
  );
}
