import requests


def checkout(cart):
    return requests.post("http://orders:8000/orders", json=cart)
