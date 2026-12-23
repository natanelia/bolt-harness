type Link = readonly [string, string];
function removeLinks(links: readonly Link[], gone: ReadonlySet<string>): Link[] {
  return links.filter(([from, to]) => !gone.has(from));
}
