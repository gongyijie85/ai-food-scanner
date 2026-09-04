"""禁止将 .env / secrets.toml 提交到仓库."""

import subprocess
import sys

FORBIDDEN = [".env", "secrets.toml", ".env.local"]


def main() -> int:
    out = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    files = [f.strip() for f in out.splitlines() if f.strip()]
    bad = [
        f
        for f in files
        if any(f.endswith(name) or f == name or name in f for name in FORBIDDEN)
    ]
    # 精确：根目录 .env / .streamlit/secrets.toml
    bad = [
        f
        for f in files
        if f == ".env" or f == ".env.local" or f.endswith("secrets.toml")
    ]
    if bad:
        print("❌ 禁止提交环境密钥文件：")
        for f in bad:
            print("  -", f)
        print(
            "请 `git restore --staged <file>` 并确认 .gitignore 已包含 .env / .streamlit/secrets.toml。"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
