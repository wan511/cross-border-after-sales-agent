"""本地模拟订单查询接口的自动化测试。"""

from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


def test_query_order_returns_status_and_logistics_advice() -> None:
    """存在的订单应返回状态、物流信息和下一步建议。"""

    response = client.post("/api/orders/query", json={"order_number": "ORD-100001"})

    assert response.status_code == 200
    assert response.json() == {
        "order_number": "ORD-100001",
        "status": "已发货",
        "logistics_provider": "DHL",
        "tracking_number": "DHL-TEST-100001",
        "advice": "包裹已交给 DHL，建议在 24 小时后使用运单号查询最新物流轨迹。",
    }


def test_query_order_returns_not_found_for_a_valid_but_missing_order() -> None:
    """格式正确但没有对应模拟数据时，应明确返回 404。"""

    response = client.post("/api/orders/query", json={"order_number": "ORD-999999"})

    assert response.status_code == 404
    assert response.json()["detail"] == {
        "code": "order_not_found",
        "message": "未找到订单 ORD-999999。",
    }


def test_query_order_rejects_an_invalid_order_number_format() -> None:
    """缺少 ORD- 前缀或位数不对的订单号应被拒绝。"""

    response = client.post("/api/orders/query", json={"order_number": "100001"})

    assert response.status_code == 422
    assert response.json()["detail"] == {
        "code": "invalid_order_number",
        "message": "订单号格式应为 ORD- 加 6 位数字，例如 ORD-100001。",
    }
