import requests
from fastapi import FastAPI

from shared_lib import fmt

app = FastAPI()


def helper(x):
    return fmt(x)


@app.get("/api/orders")
def list_orders():
    return helper([])


@app.post("/api/orders/{order_id}/pay")
def pay(order_id: int):
    requests.post("https://example.com/hooks/paid", json={})
    return {}


class Service:
    def run(self):
        return helper(1)
