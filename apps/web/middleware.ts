import { NextResponse, type NextRequest } from "next/server";

// Visitors without a session see the landing page at "/". Signed-in users still get Today.
// The landing page is a standalone static file (public/landing.html) so its styles never mix with the app's.
export function middleware(req: NextRequest) {
  if (!req.cookies.has("retention_session")) {
    // The landing page is written for US clinics (HIPAA, TCPA). The EU server goes straight to sign-in.
    if (process.env.REGION === "eu") return NextResponse.redirect(new URL("/login", req.url));
    return NextResponse.rewrite(new URL("/landing.html", req.url));
  }
  return NextResponse.next();
}

export const config = { matcher: ["/"] };
