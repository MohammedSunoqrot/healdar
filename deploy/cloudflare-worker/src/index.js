// Healdar — Cloudflare Worker that serves the HuggingFace Space at
// https://healdar.sunoqrot.com
//
// The app itself still runs on the HuggingFace Space; this Worker forwards
// every request (pages, static assets and Streamlit's websocket) to it, so
// visitors only ever see the sunoqrot.com address.
//
// Files in ./public (the About page, robots.txt, sitemap.xml, the share image
// and icons) are served by Cloudflare directly and never reach this code.
//
// Search engines and link previews read the page's HTML before any
// JavaScript runs, and Streamlit's page only says "Streamlit". So on the way
// through, the Worker gives the page a real title, description, share card
// and a short readable summary in place of "enable JavaScript".

const ORIGIN_HOST = "mohammedsunoqrot-healdar.hf.space";
const ORIGIN = `https://${ORIGIN_HOST}`;
const SITE = "https://healdar.sunoqrot.com";

const TITLE = "Healdar · Health AI regulation assistant (SFDA, EU MDR, AI Act, FDA)";
const DESCRIPTION =
  "Ask about health AI and medical device software regulation in English or Arabic. " +
  "Healdar answers from 63 official documents (SFDA, SDAIA, UAE, Qatar, EU MDR and AI Act, " +
  "US FDA, WHO, IMDRF) and cites the document and page for every claim.";
const SHARE_TITLE = "Healdar · Health AI regulation, answered with citations";

const HEAD_TAGS = `
<meta name="description" content="${DESCRIPTION}">
<link rel="canonical" href="${SITE}/">
<link rel="icon" type="image/png" href="/favicon.png">
<meta name="theme-color" content="#232F3A">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Healdar">
<meta property="og:title" content="${SHARE_TITLE}">
<meta property="og:description" content="${DESCRIPTION}">
<meta property="og:url" content="${SITE}/">
<meta property="og:image" content="${SITE}/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:locale" content="en_US">
<meta property="og:locale:alternate" content="ar_SA">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="${SHARE_TITLE}">
<meta name="twitter:description" content="${DESCRIPTION}">
<meta name="twitter:image" content="${SITE}/og-image.png">
<script type="application/ld+json">${JSON.stringify({
  "@context": "https://schema.org",
  "@type": "WebApplication",
  name: "Healdar",
  alternateName: "Health AI Regulatory Navigator",
  url: `${SITE}/`,
  description: DESCRIPTION,
  applicationCategory: "ReferenceApplication",
  operatingSystem: "Any (web browser)",
  inLanguage: ["en", "ar"],
  isAccessibleForFree: true,
  offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
  image: `${SITE}/og-image.png`,
  author: {
    "@type": "Person",
    name: "Mohammed R. S. Sunoqrot",
    url: "https://www.linkedin.com/in/mohammed-r-s-sunoqrot",
  },
})}</script>
`;

// Shown to crawlers and to browsers with JavaScript off.
const NOSCRIPT_BODY = `
<h1>Healdar · Health AI regulation, answered with citations</h1>
<p>${DESCRIPTION}</p>
<p lang="ar" dir="rtl">هيلدار يجيب عن أسئلة تنظيم الذكاء الاصطناعي الصحي والبرمجيات الطبية بالعربية والإنجليزية، مع ذكر الوثيقة الرسمية ورقم الصفحة لكل معلومة.</p>
<p>Healdar needs JavaScript to run. <a href="/about">Read more about Healdar</a>.</p>
`;

function addSeo(response, noindex) {
  const rewriter = new HTMLRewriter()
    .on("title", {
      element(el) {
        el.setInnerContent(TITLE);
      },
    })
    .on("head", {
      element(el) {
        el.append(noindex ? '<meta name="robots" content="noindex">' : HEAD_TAGS, {
          html: true,
        });
      },
    })
    // Streamlit's own icon would otherwise compete with ours.
    .on('link[rel~="icon"]', {
      element(el) {
        if (el.getAttribute("href") !== "/favicon.png") el.remove();
      },
    })
    .on("noscript", {
      element(el) {
        el.setInnerContent(NOSCRIPT_BODY, { html: true });
      },
    });

  const out = rewriter.transform(response);
  const headers = new Headers(out.headers);
  headers.delete("Content-Length");
  if (noindex) headers.set("X-Robots-Tag", "noindex");
  return new Response(out.body, { status: out.status, statusText: out.statusText, headers });
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const publicOrigin = url.origin;
    // The usage page (?stats) must never show up in search results.
    const noindex = url.searchParams.has("stats");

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

    const type = response.headers.get("Content-Type") || "";
    if (request.method === "GET" && response.ok && type.includes("text/html")) {
      return addSeo(response, noindex);
    }

    return response;
  },
};
