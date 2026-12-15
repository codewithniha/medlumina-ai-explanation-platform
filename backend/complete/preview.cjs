const http = require('node:http')
const path = require('node:path')
const next = require('next')

const fullRag = process.env.MEDLUMINA_FULL_RAG === '1'
const port = fullRag ? 3004 : 3002
const localHost = '127.0.0.1:' + port
const address = new URL(process.env.VSCODE_PROXY_URI.replace('{{port}}', String(port)))
const prefix = address.pathname.replace(/\/$/, '')
if (address.protocol !== 'https:' || prefix !== process.env.NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH ||
    !/^\/[A-Za-z0-9/_-]+\/proxy\/\d+$/.test(prefix) || !prefix.endsWith('/proxy/' + port)) {
  throw new Error('The combined build does not match the institution preview path.')
}

const app = next({ dev: false, dir: path.resolve(__dirname, '../..'), hostname: '127.0.0.1', port })
const handler = app.getRequestHandler()
app.prepare().then(() => {
  const server = http.createServer((request, response) => {
    const origin = request.headers.origin
    const safe = request.method === 'GET' || request.method === 'HEAD'
    const sameOrigin = origin === address.origin || (fullRag &&
      (origin === 'http://localhost:' + port || origin === 'http://' + localHost))
    if ((origin && !sameOrigin) || (!safe && !sameOrigin) ||
        request.headers['sec-fetch-site'] === 'cross-site') {
      response.writeHead(403, { 'Cache-Control': 'no-store' }).end('Open the private workspace preview directly.')
      return
    }
    if (!fullRag || (request.url !== prefix && !request.url.startsWith(prefix + '/'))) {
      request.url = prefix + request.url
    }
    request.headers.host = localHost
    request.headers['x-forwarded-host'] = localHost
    request.headers['x-forwarded-proto'] = 'http'
    if (origin) request.headers.origin = 'http://' + localHost
    void handler(request, response)
  })
  server.on('error', error => {
    console.error(error.message)
    process.exitCode = 1
  })
  server.listen(port, '127.0.0.1', () => console.log('Combined private frontend listening on ' + localHost))
}).catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
