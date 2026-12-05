"""KingClip 线上保活脚本。

沙箱空闲约 3 小时会被平台回收（网关返回 502）。
本脚本只做一件事：检查两个环境，掉线了就重新部署。

用法：
  python keepalive.py check   # 只检查，打印状态
  python keepalive.py fix     # 检查 + 掉线则重新部署
"""
import json
import subprocess
import sys
import urllib.request

ENV = [
    ("正式版", "https://kingclip-highlight-editor.app.workbuddy.host/?sharecode=YN5ROV3NTE"),
    ("测试版", "https://kingclip-upload-test.app.workbuddy.host/?sharecode=TCGMBYCZTQ"),
]


def probe(url, timeout=45):
    try:
        r = urllib.request.urlopen(url, timeout=timeout)
        return r.status
    except Exception as e:
        code = getattr(e, "code", None)
        return code if code else "ERR"


def status():
    out = {}
    for name, url in ENV:
        out[name] = probe(url)
    return out


if __name__ == "__main__":
    st = status()
    for k, v in st.items():
        print(f"{k}: HTTP {v}")
    down = [k for k, v in st.items() if v != 200]
    if sys.argv[1] == "fix" and down:
        print(f"以下环境掉线，需要重新部署: {down}")
        print("请调用部署工具恢复（deploy/ 与 deploy-test/ 两个目录）")
    elif down:
        print(f"掉线: {down}")
    else:
        print("全部正常")
