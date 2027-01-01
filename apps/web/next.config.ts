import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The dev server otherwise refuses its own scripts to a page opened on 127.0.0.1.
  allowedDevOrigins: ["127.0.0.1"],
  transpilePackages: ["@starter/config", "@starter/schemas", "@starter/service-clients"],
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Cache-Control", value: "no-store" },
        ],
      },
      {
        source: "/api/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: "default-src 'none'; frame-ancestors 'none'",
          },
        ],
      },
    ];
  },
};

export default nextConfig;
