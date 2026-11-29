import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Closet photos are presigned S3 URLs that expire; show them as plain <img>, no optimiser.
  images: { unoptimized: true },
};

export default nextConfig;
