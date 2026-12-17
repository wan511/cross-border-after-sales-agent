"""第一阶段后端健康检查的自动化测试。"""

from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_check_returns_expected_service_status() -> None:
    """健康检查应返回可供前端识别的服务状态。"""

    client = TestClient(app)

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "customer-service-api",
    }
