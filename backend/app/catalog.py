"""Merchant-owned product listings.

The catalogue is deliberately separate from the demo order fixture: an order is
historical fulfilment data, while a listing is inventory a merchant controls.
Both implementations enforce merchant ownership at the repository boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Protocol


@dataclass(frozen=True)
class MerchantProduct:
    product_id: str
    merchant_username: str
    name: str
    description: str
    price_cents: int
    stock_quantity: int
    status: str
    created_at: str


class ProductRepository(Protocol):
    def list_products(self, merchant_username: str, limit: int = 50, offset: int = 0) -> list[MerchantProduct]: ...

    def create_product(
        self,
        merchant_username: str,
        name: str,
        description: str,
        price_cents: int,
        stock_quantity: int,
    ) -> MerchantProduct: ...


class MemoryProductRepository:
    def __init__(self) -> None:
        self._products: list[MerchantProduct] = []
        self._sequence = 0
        self._lock = Lock()

    def list_products(self, merchant_username: str, limit: int = 50, offset: int = 0) -> list[MerchantProduct]:
        normalized = merchant_username.casefold()
        with self._lock:
            products = [item for item in self._products if item.merchant_username.casefold() == normalized]
            return products[offset : offset + limit]

    def create_product(
        self,
        merchant_username: str,
        name: str,
        description: str,
        price_cents: int,
        stock_quantity: int,
    ) -> MerchantProduct:
        with self._lock:
            self._sequence += 1
            product = MerchantProduct(
                product_id=f"PRD-{self._sequence:06d}",
                merchant_username=merchant_username,
                name=name,
                description=description,
                price_cents=price_cents,
                stock_quantity=stock_quantity,
                status="active",
                created_at=datetime.now(UTC).isoformat(),
            )
            self._products.insert(0, product)
            return product


class PostgresProductRepository:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def _connect(self):
        import psycopg

        return psycopg.connect(self._database_url)

    @staticmethod
    def _from_row(row: tuple[object, ...]) -> MerchantProduct:
        return MerchantProduct(
            product_id=f"PRD-{int(row[0]):06d}",
            merchant_username=str(row[1]),
            name=str(row[2]),
            description=str(row[3]),
            price_cents=int(row[4]),
            stock_quantity=int(row[5]),
            status=str(row[6]),
            created_at=row[7].isoformat(),  # type: ignore[union-attr]
        )

    def list_products(self, merchant_username: str, limit: int = 50, offset: int = 0) -> list[MerchantProduct]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, merchant_username, name, description, price_cents, stock_quantity, status, created_at
                FROM merchant_products
                WHERE LOWER(merchant_username) = LOWER(%s)
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                (merchant_username, limit, offset),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def create_product(
        self,
        merchant_username: str,
        name: str,
        description: str,
        price_cents: int,
        stock_quantity: int,
    ) -> MerchantProduct:
        with self._connect() as connection:
            row = connection.execute(
                """
                INSERT INTO merchant_products (merchant_username, name, description, price_cents, stock_quantity)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, merchant_username, name, description, price_cents, stock_quantity, status, created_at
                """,
                (merchant_username, name, description, price_cents, stock_quantity),
            ).fetchone()
        return self._from_row(row)


def build_product_repository(database_url: str | None) -> ProductRepository:
    return PostgresProductRepository(database_url) if database_url else MemoryProductRepository()
