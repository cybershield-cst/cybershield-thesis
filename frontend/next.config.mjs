/** @type {import('next').NextConfig} */
const nextConfig = {
  // Build as static HTML/JS (out/), served by nginx in the container (frontend/Dockerfile).
  // The app has no server-side features, so no Node server is needed. `next dev` is unaffected.
  output: "export",
  trailingSlash: true,
};

export default nextConfig;

