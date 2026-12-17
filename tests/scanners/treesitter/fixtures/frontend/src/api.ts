import { thing } from "./util";

const BASE = "http://localhost:8000";

export async function loadOrders() {
  return fetch(`${BASE}/api/orders`);
}

export const pay = (id: string) =>
  fetch(`/api/orders/${id}/pay`, { method: "POST" });

export class Client {
  list() {
    return thing();
  }
}
