import { key } from "./terms.ts";

type Product = { sku: string; name: string; active: boolean };

export function search(products: Product[], query: string): string[] {
  const term = query.toLowerCase();
  if (!term) return [];
  return products
    .filter(product => product.active && key(product.name).includes(term))
    .map(product => product.sku);
}
