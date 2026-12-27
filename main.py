import asyncio
import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

app = FastAPI()
prices = {"espresso": 150, "cappuccino": 220, "tea": 120}
orders = {}


class OrderCreate(BaseModel):
    drink: Literal["espresso", "cappuccino", "tea"]
    quantity: int = Field(strict=True, ge=1, le=10)


logger = logging.getLogger("orders")
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler(sys.stdout))
logger.propagate = False


def log_order(event, order_id):
    logger.info(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": "INFO",
        "event": event,
        "order_id": order_id,
    }))


requests_total = Counter(
    "http_requests_total", "HTTP requests", ["method", "path", "status"]
)
duration = Histogram(
    "http_request_duration_seconds", "Request duration", ["method", "path"],
    buckets=(0.005, 0.01, 0.05, 0.1, 0.2, 0.205, 0.21, 0.25, 0.5, 1, 2, 5)
)
created = Counter("orders_created_total", "Created orders", ["drink"])
in_progress = Gauge("orders_in_progress", "Orders in progress")


@app.middleware("http")
async def collect_metrics(request: Request, call_next):
    if request.url.path in ("/metrics", "/health"):
        return await call_next(request)

    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        elapsed = time.perf_counter() - start
        route = request.scope.get("route")
        path = route.path if route else "unmatched"
        requests_total.labels(request.method, path, str(status)).inc()
        duration.labels(request.method, path).observe(elapsed)


@app.post("/orders", status_code=201)
async def create_order(data: OrderCreate):
    order_id = str(uuid4())
    total = prices[data.drink] * data.quantity
    await asyncio.sleep(0.2)  # Имитация оплаты

    order = {
        "id": order_id,
        "drink": data.drink,
        "quantity": data.quantity,
        "total": total,
        "status": "in_progress",
    }
    orders[order_id] = order
    created.labels(data.drink).inc()
    in_progress.inc()
    log_order("order_created", order_id)
    return order


@app.post("/orders/{order_id}/complete")
async def complete_order(order_id: str):
    if order_id not in orders:
        raise HTTPException(404, "Заказ не найден")
    order = orders[order_id]
    if order["status"] == "completed":
        raise HTTPException(409, "Заказ уже выполнен")

    order["status"] = "completed"
    in_progress.dec()
    log_order("order_completed", order_id)
    return order


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
