"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/** 버튼 하나의 보내기: 두 번 눌리지 않게 막고, 오류를 보여주고, 끝나면 화면을 새로 읽는다. */
export function useSend() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(work: () => Promise<unknown>): Promise<boolean> {
    if (busy) return false;
    setBusy(true);
    setError("");
    try {
      await work();
      router.refresh();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "문제가 생겼어요. 다시 눌러 주세요.");
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}
