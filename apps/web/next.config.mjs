/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // These pages moved into Settings tabs. Old links and bookmarks still work.
  async redirects() {
    return [
      { source: "/team", destination: "/settings/team", permanent: false },
      { source: "/connections", destination: "/settings/connections", permanent: false },
      { source: "/audit", destination: "/settings/audit", permanent: false },
      { source: "/how-sending-works", destination: "/settings/sending", permanent: false },
      { source: "/security", destination: "/settings/security", permanent: false },
    ];
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};
export default nextConfig;
