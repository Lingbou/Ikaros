// Source runs need current UI files even while an older service keeps a turn or terminal alive.
const fs = require("node:fs");
const path = require("node:path");
const installed = new WeakSet();
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml" };

function install(session, root, origin) {
  if (installed.has(session) || !fs.existsSync(path.join(root, "index.html"))) return;
  const files = new Map(fs.readdirSync(root, { withFileTypes: true })
    .filter((entry) => entry.isFile() && types[path.extname(entry.name)])
    .map(({ name }) => [name === "index.html" ? "/" : `/${name}`, path.join(root, name)]));
  session.protocol.handle("http", async (request) => {
    // Keep service authentication, redirects, API streaming and response security headers in charge.
    const response = await session.fetch(request, { bypassCustomProtocolHandlers: true });
    const url = new URL(request.url);
    const file = url.origin === origin() && request.method === "GET" ? files.get(url.pathname) : null;
    // Chromium's fetch establishes the service cookie; the navigation must also drop its one-time token.
    if (file && url.pathname === "/" && url.searchParams.has("token") && response.status === 200) {
      await response.body?.cancel();
      return Response.redirect(url.origin + "/", 303);
    }
    // A 404 comes after the service's sign-in check: the service is older than a file added to the UI since.
    const added = response.status === 404 && url.pathname !== "/";
    if (!file || (response.status !== 200 && !added) || url.searchParams.has("token")) return response;
    let body = await fs.promises.readFile(file);
    if (url.pathname === "/") {
      // the service puts the chosen theme on the page (server.themed); the page from disk keeps it
      const theme = (await response.text()).match(/^<html[^>]*\sdata-theme="(light|dark)"/m)?.[1];
      if (theme) body = Buffer.from(String(body).replace("<html", `<html data-theme="${theme}"`));
    } else await response.body?.cancel();
    const headers = new Headers(response.headers);
    for (const key of ["content-length", "content-encoding", "etag", "last-modified"]) headers.delete(key);
    headers.set("content-type", types[path.extname(file)]);
    headers.set("cache-control", "no-store");
    if (added) headers.delete("content-security-policy");  // the 404's policy is for an error page, not this file
    return new Response(body, { status: 200, headers });
  });
  installed.add(session);
}

module.exports = { install };
