"""预提交钩子：扫描暂存区中是否包含真实密钥."""

import re
import subprocess
import sys

# 匹配真实密钥形态（非占位符）
PATTERNS = [
    (re.compile(r"tp-[a-z0-9]{20,}"), "MiMo Token Plan key (tp-...)"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "Agnes/OpenAI-like key (sk-...)"),
    (re.compile(r"MIMO_API_KEY\s*=\s*tp-[a-z0-9]"), "MIMO_API_KEY assignment"),
    (re.compile(r"AGNES_API_KEY\s*=\s*sk-"), "AGNES_API_KEY assignment"),
]

ALLOWLIST = [
    "tp-你的密钥",
    "sk-你的密钥",
    "your-qwen-api-key-here",
    "your-zhipu-api-key-here",
    ".pre-commit-config.yaml",
    "check_secrets.py",
]


def staged_files():
    out = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    return [f.strip() for f in out.splitlines() if f.strip()]


def staged_diff(path: str) -> str:
    try:
        return subprocess.check_output(
            ["git", "diff", "--cached", "--", path],
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
    except subprocess.CalledProcessError:
        return ""


def main() -> int:
    files = staged_files()
    violations = []
    for f in files:
        diff = staged_diff(f)
        if not diff:
            continue
        for pat, label in PATTERNS:
            for m in pat.finditer(diff):
                hit = m.group(0)[:40]
                # allowlist: 占位符或本文件自身
                if any(a in hit or a in f for a in ALLOWLIST):
                    continue
                # 跳过 example / doc 中带 "你的密钥"
                window_start = max(0, m.start() - 30)
                window_end = m.end() + 30
                if "你的密钥" in diff[window_start:window_end]:
                    continue
                violations.append(f"{f}: {label} -> {hit}...")
    if violations:
        print("❌ 检测到可能的密钥泄露，已阻止提交：")
        for v in violations:
            print("  -", v)
        print(
            "\n请将真实 key 仅放在本地 .env（已被 .gitignore），并用 `git restore --staged <file>` 移除暂存。"
        )
        print("占位符请用 tp-你的密钥 / sk-你的密钥。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
