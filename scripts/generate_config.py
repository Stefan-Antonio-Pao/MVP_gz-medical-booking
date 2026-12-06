import configparser
import secrets
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 3:
        print("用法：generate_config.py 示例配置 输出配置", file=sys.stderr)
        return 2
    source = Path(sys.argv[1])
    target = Path(sys.argv[2])
    if target.exists():
        print("配置已存在，未覆盖：%s" % target)
        return 0
    parser = configparser.ConfigParser(interpolation=None)
    with source.open("r", encoding="utf-8") as handle:
        parser.read_file(handle)
    parser.set("application", "secret_key", secrets.token_urlsafe(48))
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        parser.write(handle)
    print("已生成配置：%s" % target)
    return 0


if __name__ == "__main__":
    sys.exit(main())

