function removeLinks(links, gone) {
  return links.filter(([from, to]) => !gone.has(from));
}
