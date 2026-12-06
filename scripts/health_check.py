import sys
import urllib.error
import urllib.request


def main():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=10) as response:
            body = response.read().decode("utf-8", "replace")
            if response.status == 200 and '"ok"' in body:
                print("健康检查成功。")
                return 0
    except (OSError, urllib.error.URLError) as exc:
        print("健康检查失败：%s" % exc, file=sys.stderr)
        return 1
    print("健康检查失败：服务返回异常。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

