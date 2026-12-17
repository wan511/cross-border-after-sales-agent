"""测试进程永远不读取开发者本机的生产模式或模型密钥。"""

from __future__ import annotations

import os


os.environ["APP_ENV"] = "test"
os.environ["ALLOWED_ORIGINS"] = "http://127.0.0.1:5173,http://localhost:5173"
os.environ["KIMI_API_KEY"] = ""
os.environ["INTENT_CLASSIFIER_ENABLED"] = "false"
os.environ.pop("EDGE_QWEN_BASE_URL", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("DATABASE_URL", None)
