"""生成合成测试视频（无真实样本时用于验证链路）。

用法：
    python scripts/make_sample.py
    python scripts/make_sample.py --width 1920 --height 1080 --duration 120
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kingclip.testing.synth import DEFAULT_TIMELINE, build_video  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成合成录屏样本")
    parser.add_argument("--out", default="data/generated/synthetic.mp4")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--duration", type=float, default=40.0)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()

    truth = build_video(
        args.out,
        width=args.width,
        height=args.height,
        fps=args.fps,
        duration=args.duration,
        timeline=DEFAULT_TIMELINE,
    )
    print(f"已生成 {args.out}")
    print(f"真值时间轴已写入 {Path(args.out).with_suffix('.truth.json')}")
    for event in truth["events"]:
        print(f"  {event['start']:>6.1f}-{event['end']:<6.1f} {event['event_type']:<12} {event['text']}")
    print("\n注意：合成样本只能验证逻辑正确性，不代表真实录屏的识别准确率。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
