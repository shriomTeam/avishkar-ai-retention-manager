import { NextResponse, type NextRequest } from "next/server";

// Visitors without a session see the landing page at "/". Signed-in users still get Today.
// The landing page is a standalone static file (public/landing.html) so its styles never mix with the app's.
export function middleware(req: NextRequest) {
  if (!req.cookies.has("retention_session")) return NextResponse.rewrite(new URL("/landing.html", req.url));
  return NextResponse.next();
}

export const config = { matcher: ["/"] };
