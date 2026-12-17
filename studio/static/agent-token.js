/* Attach the optional Agent Access token to same-origin API calls.
 *
 * The Studio only asks for a token when H3_STUDIO_TOKEN is set and the
 * request does not come from this machine. A remote browser receives it once
 * through ?token=... in the page address; it is kept in this tab only and
 * removed from the address bar.
 */
(() => {
  "use strict";

  const KEY = "h3-studio-token";

  const read = () => {
    try {
      return sessionStorage.getItem(KEY) || "";
    } catch (_) {
      return "";
    }
  };

  try {
    const url = new URL(window.location.href);
    const fromUrl = url.searchParams.get("token");
    if (fromUrl) {
      sessionStorage.setItem(KEY, fromUrl);
      url.searchParams.delete("token");
      window.history.replaceState({}, "", url.toString());
    }
  } catch (_) {
    /* ignore */
  }

  const original = window.fetch.bind(window);

  window.fetch = (input, init) => {
    const token = read();
    if (!token) return original(input, init);
    const target = typeof input === "string" ? input : (input && input.url) || "";
    let sameOrigin = target.startsWith("/api/");
    if (!sameOrigin && !target.startsWith("/")) {
      try {
        const parsed = new URL(target, window.location.href);
        sameOrigin = parsed.origin === window.location.origin && parsed.pathname.startsWith("/api/");
      } catch (_) {
        sameOrigin = false;
      }
    }
    if (!sameOrigin) return original(input, init);
    const headers = new Headers((init && init.headers) || (typeof input === "object" && input.headers) || {});
    if (!headers.has("Authorization")) headers.set("Authorization", "Bearer " + token);
    return original(input, { ...(init || {}), headers });
  };
})();
