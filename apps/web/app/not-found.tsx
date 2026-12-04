import Link from "next/link";

export default function NotFound() {
  return (
    <main className="lost">
      <div className="lost__code">Error 404</div>
      <h1>We could not find that page</h1>
      <p>The link may be old, or the page may have moved. Your patients and messages are safe.</p>
      <Link href="/" className="cta-btn" style={{ textDecoration: "none" }}>Go to Today</Link>
    </main>
  );
}
