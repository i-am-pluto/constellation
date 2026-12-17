export async function loadOrders(): Promise<string[]> {
  const r = await fetch("/api/orders");
  return r.json();
}
