from fastapi import FastAPI

app = FastAPI()


@app.post("/orders")
def create_order(order: dict):
    return {"id": 1, **order}
