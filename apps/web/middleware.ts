import { NextResponse, type NextRequest } from "next/server";

// Visitors without a session see the landing page at "/". Signed-in users still get Today.
export function middleware(req: NextRequest) {
  if (!req.cookies.has("retention_session")) return NextResponse.rewrite(new URL("/landing", req.url));
  return NextResponse.next();
}

export const config = { matcher: ["/"] };
