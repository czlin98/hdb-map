// Whole thousands, and two decimals of a million from $1m up. 999,500 would round to "$1000k".
export function formatPrice(dollars: number): string {
  if (dollars < 999_500) return `$${Math.round(dollars / 1000)}k`;
  return `$${(dollars / 1_000_000).toFixed(2)}m`;
}
