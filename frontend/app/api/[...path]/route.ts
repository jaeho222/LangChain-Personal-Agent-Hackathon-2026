import type { NextRequest } from "next/server";

// 브라우저는 같은 도메인만 부르고, 백엔드는 외부에 열지 않는다. 주소를 실행 시점에 읽으려고 rewrites 대신 쓴다.
async function proxy(req: NextRequest) {
  // 다른 사이트가 사용자의 브라우저로 승인 요청을 보내지 못하게 한다.
  const site = req.headers.get("sec-fetch-site");
  if (req.method === "POST" && site && site !== "same-origin") {
    return Response.json({ detail: "다른 사이트에서 보낸 요청은 받지 않아요." }, { status: 403 });
  }
  const base = process.env.API_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${base}${req.nextUrl.pathname}${req.nextUrl.search}`, {
      method: req.method,
      headers: { "content-type": "application/json" },
      body: req.method === "POST" ? await req.text() : undefined,
      cache: "no-store",
    });
    if (res.status === 204) return new Response(null, { status: 204 });
    const type = res.headers.get("content-type") ?? "application/json";
    return new Response(res.body, { status: res.status, headers: { "content-type": type } });
  } catch {
    return Response.json({ detail: "러비 서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요." }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST };
