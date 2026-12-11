export function apiUrl(base: string, pathAndSearch: string): URL {
  const parsed = new URL(base);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("API_URL must use http or https");
  }

  const prefix = parsed.pathname.replace(/\/+$/, "");
  const suffix = pathAndSearch.startsWith("/") ? pathAndSearch : `/${pathAndSearch}`;
  const queryIndex = suffix.indexOf("?");
  const pathPart = queryIndex === -1 ? suffix : suffix.slice(0, queryIndex);
  const searchPart = queryIndex === -1 ? "" : suffix.slice(queryIndex);

  const target = new URL(parsed.href);
  target.pathname = `${prefix}${pathPart}`;
  target.search = searchPart;
  target.hash = "";
  return target;
}
