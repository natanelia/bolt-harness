export function buildUrl(base, segments, query) {
  const path = segments.map(String).join("/");
  return base.replace(/\/$/, "") + "/" + path + (query ? "?" + query : "");
}
