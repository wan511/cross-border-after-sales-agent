"""本地模拟订单数据的读取与订单号校验。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .language import Language


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ORDERS_FILE = PROJECT_ROOT / "data" / "orders.json"
ORDER_NUMBER_PATTERN = re.compile(r"^ORD-\d{6}$")


class InvalidOrderNumberError(ValueError):
    """订单号不满足演示系统的格式要求。"""


class OrderNotFoundError(LookupError):
    """订单号格式正确，但本地模拟数据中没有该订单。"""


class OrderAccessDeniedError(LookupError):
    """订单存在，但并不属于当前登录的顾客。"""


class OrdersDataUnavailableError(RuntimeError):
    """The local demonstration data cannot safely answer an order request."""


def _load_orders() -> list[dict[str, Any]]:
    """Load and minimally validate the local data once per operation.

    A malformed file is an operational failure, not a missing customer order.
    Keeping the exception distinct lets HTTP handlers return a controlled 503.
    """

    try:
        payload = json.loads(ORDERS_FILE.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise OrdersDataUnavailableError("订单演示数据暂时不可用。") from error
    orders = payload.get("orders") if isinstance(payload, dict) else None
    if not isinstance(orders, list) or not all(isinstance(order, dict) for order in orders):
        raise OrdersDataUnavailableError("订单演示数据格式无效。")
    return orders


def orders_data_is_ready() -> bool:
    try:
        _load_orders()
        return True
    except OrdersDataUnavailableError:
        return False


def normalize_order_number(order_number: str) -> str:
    """统一订单号大小写和首尾空白，并校验 ORD- 加六位数字的格式。"""

    normalized_order_number = order_number.strip().upper()
    if not ORDER_NUMBER_PATTERN.fullmatch(normalized_order_number):
        raise InvalidOrderNumberError("订单号格式应为 ORD- 加 6 位数字，例如 ORD-100001。")
    return normalized_order_number


def find_order(order_number: str) -> dict[str, Any]:
    """在本地 JSON 文件中查找模拟订单；每次查询都读取最新文件内容。"""

    normalized_order_number = normalize_order_number(order_number)
    for order in _load_orders():
        if order["order_number"] == normalized_order_number:
            return order

    raise OrderNotFoundError(f"未找到订单 {normalized_order_number}。")


ORDER_TRANSLATIONS: dict[str, dict[Language, tuple[str, str]]] = {
    "ORD-100001": {
        "en": ("Shipped", "The parcel has been handed to DHL. Please use the tracking number after 24 hours for the latest delivery updates."),
        "ar": ("تم الشحن", "تم تسليم الطرد إلى DHL. يرجى استخدام رقم التتبع بعد 24 ساعة للاطلاع على آخر تحديثات التوصيل."),
    },
    "ORD-100002": {
        "en": ("Processing", "Your order is being prepared. A carrier and tracking number will be assigned after dispatch. Please check again in 1–2 business days."),
        "ar": ("قيد المعالجة", "يجري تجهيز طلبك. ستتم إضافة شركة الشحن ورقم التتبع بعد الإرسال. يرجى المراجعة بعد يوم إلى يومي عمل."),
    },
    "ORD-100003": {
        "en": ("Delivered", "Tracking shows the parcel was delivered. If it is missing, please check around the delivery address before contacting human support."),
        "ar": ("تم التسليم", "يوضح التتبع أن الطرد تم تسليمه. إذا لم تجده، يرجى التحقق قرب عنوان التسليم قبل التواصل مع الدعم البشري."),
    },
    "ORD-100004": {
        "en": ("Processing", "Your order is being prepared. A carrier and tracking number will be assigned after dispatch. Please check again in 1–2 business days."),
        "ar": ("قيد المعالجة", "يجري تجهيز طلبك. ستتم إضافة شركة الشحن ورقم التتبع بعد الإرسال. يرجى المراجعة بعد يوم إلى يومي عمل."),
    },
}


def find_order_for_language(order_number: str, language: Language) -> dict[str, Any]:
    """按界面语言本地化演示订单状态和建议，默认中文数据保持向后兼容。"""

    order = dict(find_order(order_number))
    if language == "zh":
        return order
    translated = ORDER_TRANSLATIONS.get(order["order_number"], {}).get(language)
    if translated:
        order["status"], order["advice"] = translated
    return order


def find_order_for_customer(
    order_number: str,
    customer_username: str,
    language: Language | None = None,
) -> dict[str, Any]:
    """只返回属于当前顾客账号的订单，避免跨账号查看订单信息。"""

    order = find_order_for_language(order_number, language) if language else find_order(order_number)
    if order.get("customer_username", "").casefold() != customer_username.casefold():
        raise OrderAccessDeniedError("无权查看该订单。")
    return order


def get_customer_orders(customer_username: str, language: Language | None = None) -> list[dict[str, Any]]:
    """列出当前顾客自己的订单以及对应商家。"""

    orders: list[dict[str, Any]] = []
    for raw_order in _load_orders():
        if raw_order.get("customer_username", "").casefold() != customer_username.casefold():
            continue
        order = dict(raw_order)
        if language and language != "zh":
            translated = ORDER_TRANSLATIONS.get(order["order_number"], {}).get(language)
            if translated:
                order["status"], order["advice"] = translated
        orders.append(order)
    return orders


def get_fulfillment_overview(merchant_username: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """按商品展开本地订单，供受保护的商家工作台展示履约情况。

    演示数据将具有物流单号的订单视为已发货（包括已送达），其他订单
    归入待发货。这里保留订单号，避免把同一种商品的多笔订单错误合并，
    也让商家能回溯到对应的履约单。
    """

    shipped_items: list[dict[str, Any]] = []
    pending_items: list[dict[str, Any]] = []

    for order in _load_orders():
        if merchant_username and order.get("merchant_username", "").casefold() != merchant_username.casefold():
            continue
        destination = shipped_items if order.get("tracking_number") else pending_items
        for item in order.get("items", []):
            destination.append(
                {
                    "order_number": order["order_number"],
                    "product_name": item["product_name"],
                    "quantity": item["quantity"],
                    "status": order["status"],
                }
            )

    return {"shipped_items": shipped_items, "pending_items": pending_items}
