import requests
from flask import Flask

app = Flask(__name__)


class Checkout:
    def pay(self, order_id: str) -> int:
        return notify(order_id)


def notify(order_id: str) -> int:
    return requests.post("http://payments-api.shop.svc/notify", json={"order": order_id}).status_code
