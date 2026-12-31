function escapeRegex(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function tokenize(query: string): string[] {
  return query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
}

/**
 * Match a token against a human-readable text field (product/module name, alias, series).
 * - Pure numeric tokens ("4") must not be adjacent to other digits, preventing "4" from
 *   matching "40", "240", or "0400".
 * - Short alphanumeric tokens (1-2 chars like "4k", "3e", "3t", "2s") must start at a
 *   word boundary (and if ending in a digit, must not be followed by another digit).
 */
export function matchTextField(field: string, token: string): boolean {
  if (!field || !token) return false;
  const low = field.toLowerCase();
  if (/^\d+$/.test(token)) {
    const re = new RegExp(`(?<![0-9])${escapeRegex(token)}(?![0-9])`);
    return re.test(low);
  }
  if (/^[a-z0-9]{1,2}$/.test(token)) {
    const endBound = /[0-9]$/.test(token) ? "(?![0-9])" : "";
    const re = new RegExp(`(?<![a-z0-9])${escapeRegex(token)}${endBound}`);
    return re.test(low);
  }
  return low.includes(token);
}

/** Match an internal ID field (e.g. "wa341", "wm240", "0802") by prefix only. */
export function matchIdField(id: string, token: string): boolean {
  if (!id || !token) return false;
  return id.toLowerCase().startsWith(token);
}

function matchVersionField(version: string, token: string): boolean {
  if (!version || !token) return false;
  const low = version.toLowerCase();
  if (token.includes(".") || token.length >= 3) {
    return low.includes(token);
  }
  if (/^\d+$/.test(token)) {
    return new RegExp(`(?<![0-9])${escapeRegex(token)}(?![0-9])`).test(low);
  }
  return false;
}

function matchDateField(date: string, token: string): boolean {
  if (!date || !token) return false;
  if (token.includes("-") || token.length === 4) {
    return date.toLowerCase().includes(token);
  }
  return false;
}

export interface SearchableProduct {
  id: string;
  name: string;
  series: string;
  aliases: string[];
}

export function matchesProduct(product: SearchableProduct, query: string): boolean {
  const tokens = tokenize(query);
  if (tokens.length === 0) return true;

  // Single token: match name, alias, series, or ID prefix
  if (tokens.length === 1) {
    const tok = tokens[0];
    return (
      matchTextField(product.name, tok) ||
      matchTextField(product.series, tok) ||
      product.aliases.some((alias) => matchTextField(alias, tok)) ||
      matchIdField(product.id, tok)
    );
  }

  // Multi-token: first allow exact product ID prefix if user explicitly included it (>=2 chars)
  const idMatchedToken = tokens.some(
    (tok) => tok.length >= 2 && matchIdField(product.id, tok)
  );
  if (idMatchedToken) {
    return tokens.every(
      (tok) =>
        (tok.length >= 2 && matchIdField(product.id, tok)) ||
        matchTextField(product.name, tok) ||
        matchTextField(product.series, tok) ||
        product.aliases.some((alias) => matchTextField(alias, tok))
    );
  }

  // Otherwise, avoid cross-field noise: all tokens must match within (name + series)
  // OR all tokens must match within a single alias (+ series).
  const nameAndSeries = `${product.name} ${product.series}`;
  if (tokens.every((tok) => matchTextField(nameAndSeries, tok))) {
    return true;
  }
  return product.aliases.some((alias) => {
    const aliasAndSeries = `${alias} ${product.series}`;
    return tokens.every((tok) => matchTextField(aliasAndSeries, tok));
  });
}

export interface SearchableRelease {
  productId: string;
  productName: string;
  series: string;
  version: string;
  releasedTime: string;
}

export function matchesReleaseItem(item: SearchableRelease, query: string): boolean {
  const tokens = tokenize(query);
  if (tokens.length === 0) return true;
  return tokens.every(
    (tok) =>
      matchTextField(item.productName, tok) ||
      matchTextField(item.series, tok) ||
      (tok.length >= 2 && matchIdField(item.productId, tok)) ||
      (tokens.length === 1 && matchIdField(item.productId, tok)) ||
      matchVersionField(item.version, tok) ||
      matchDateField(item.releasedTime, tok)
  );
}

export interface SearchableModule {
  productId?: string;
  productName?: string;
  series?: string;
  moduleId: string;
  moduleName: string;
  version: string;
  buildDate: string;
  arTag: string;
  filename: string;
  encKey?: string;
}

export function matchesModuleItem(item: SearchableModule, query: string): boolean {
  const tokens = tokenize(query);
  if (tokens.length === 0) return true;
  return tokens.every((tok) => {
    if (item.productName && matchTextField(item.productName, tok)) return true;
    if (item.series && matchTextField(item.series, tok)) return true;
    if (
      item.productId &&
      ((tokens.length === 1 || tok.length >= 2) && matchIdField(item.productId, tok))
    ) {
      return true;
    }
    if (matchIdField(item.moduleId, tok)) return true;
    if (matchTextField(item.moduleName, tok)) return true;
    if (matchVersionField(item.version, tok)) return true;
    if (matchDateField(item.buildDate, tok)) return true;
    if (item.arTag && item.arTag.toLowerCase().startsWith(tok)) return true;
    if (item.encKey && item.encKey.toLowerCase().startsWith(tok)) return true;
    if (
      (tok.includes(".") || tok.includes("_") || tok.length >= 4) &&
      item.filename.toLowerCase().includes(tok)
    ) {
      return true;
    }
    return false;
  });
}
