/** @type {import('next').NextConfig} */
const nextConfig = {
  images: { unoptimized: true },
  basePath: process.env.NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH,
  skipTrailingSlashRedirect: Boolean(process.env.NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH),
  async headers() {
    return [{
      source: '/:path*',
      headers: [
        { key: 'Referrer-Policy', value: 'no-referrer' },
        { key: 'X-Content-Type-Options', value: 'nosniff' },
        { key: 'X-Frame-Options', value: 'DENY' },
        { key: 'Cache-Control', value: 'no-store' },
      ],
    }]
  },
}

export default nextConfig
