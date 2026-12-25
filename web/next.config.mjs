/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Pin the tracing root to this app, so a lockfile further up the directory
  // tree can never make Next infer the wrong workspace root.
  outputFileTracingRoot: import.meta.dirname,
  // `pg` is a native-ish server dependency; keep it out of any bundling attempt.
  serverExternalPackages: ["pg"],
  // A route segment literally named "index" collides with Next's internal
  // manifest key for the root page, so the canonical paths are /indices/*.
  // The originally-specified /index/* URLs redirect permanently.
  async redirects() {
    return [
      { source: "/index/ge500", destination: "/indices/ge500", permanent: true },
      { source: "/index/ge500-equal", destination: "/indices/ge500-equal", permanent: true },
      { source: "/index", destination: "/indices/ge500", permanent: true },
    ];
  },
  experimental: {
    // How long one visitor's browser reuses a page it has already shown. What
    // spares the database for everybody is `revalidate` in each page.
    staleTimes: { dynamic: 300, static: 900 },
  },
};

export default nextConfig;
