import { NextRequest } from "next/server";

// Same-origin proxy to the API. The browser only talks to this app, so the session cookie stays first-party.
export const dynamic = "force-dynamic";

const FORWARD_REQUEST = ["cookie", "content-type", "origin", "accept"];
const FORWARD_RESPONSE = ["content-type", "content-disposition"];

async function handler(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const base = process.env.API_URL;
  if (!base) return Response.json({ detail: "API_URL is not set" }, { status: 500 });
  const { path } = await ctx.params;
  const url = `${base}/api/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  for (const h of FORWARD_REQUEST) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const hasBody = !["GET", "HEAD"].includes(req.method);
  let upstream: Response;
  try {
    upstream = await fetch(url, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "The service is not reachable. Try again." }, { status: 502 });
  }
  const out = new Headers();
  for (const h of FORWARD_RESPONSE) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  for (const c of upstream.headers.getSetCookie()) out.append("set-cookie", c);
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { handler as GET, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
