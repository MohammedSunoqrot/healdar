// Healdar — Cloudflare Worker that serves the HuggingFace Space at
// https://healdar.sunoqrot.com
//
// The app itself still runs on the HuggingFace Space; this Worker forwards
// every request (pages, static assets and Streamlit's websocket) to it, so
// visitors only ever see the sunoqrot.com address.

const ORIGIN_HOST = "mohammedsunoqrot-healdar.hf.space";
const ORIGIN = `https://${ORIGIN_HOST}`;

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const publicOrigin = url.origin;

    url.protocol = "https:";
    url.hostname = ORIGIN_HOST;
    url.port = "";

    const headers = new Headers(request.headers);
    // Streamlit rejects a websocket whose Origin doesn't match the host it is
    // served from, so present the request as coming from the Space itself.
    if (headers.has("Origin")) headers.set("Origin", ORIGIN);
    if (headers.has("Referer")) {
      headers.set("Referer", headers.get("Referer").replace(publicOrigin, ORIGIN));
    }
    headers.set("X-Forwarded-Host", new URL(request.url).host);
    headers.set("X-Forwarded-Proto", "https");

    // Websocket upgrades (Streamlit's /_stcore/stream) pass straight through:
    // returning the origin's 101 response hands the socket to the browser.
    const response = await fetch(url.toString(), {
      method: request.method,
      headers,
      body: request.body,
      redirect: "manual",
    });

    if (response.status === 101) return response;

    // Keep any redirect on the public address rather than bouncing the
    // visitor to *.hf.space.
    const location = response.headers.get("Location");
    if (location && location.startsWith(ORIGIN)) {
      const rewritten = new Response(response.body, response);
      rewritten.headers.set("Location", location.replace(ORIGIN, publicOrigin));
      return rewritten;
    }

    return response;
  },
};
