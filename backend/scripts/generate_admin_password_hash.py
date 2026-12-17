"""交互式生成可放入 .env 的管理员密码哈希。"""

from __future__ import annotations

import getpass

from backend.app.security import generate_password_hash


def main() -> None:
    password = getpass.getpass("请输入至少 12 位的管理员密码：")
    confirmation = getpass.getpass("请再次输入管理员密码：")
    if password != confirmation:
        raise SystemExit("两次输入不一致，未生成任何哈希。")
    print(generate_password_hash(password))


if __name__ == "__main__":
    main()
