"""结果呈现：控制台摘要 + Markdown 测试报告片段。"""

from __future__ import annotations

from kingclip.pipeline import AnalyzeResult

EVENT_ORDER = {
    "first_blood": 0,
    "double_kill": 1,
    "triple_kill": 2,
    "quadra_kill": 3,
    "penta_kill": 4,
    "team_wipe": 5,
}


def console_summary(result: AnalyzeResult) -> str:
    m = result.metrics.as_dict()
    lines = [
        "",
        "── 视频 ────────────────────────────────────────────",
        f"  文件      {result.meta.path}",
        f"  分辨率    {result.meta.display_size[0]}x{result.meta.display_size[1]}"
        f"  ({result.meta.codec}, {result.meta.fps:.2f} fps, 旋转 {result.meta.rotation}°)",
        f"  时长      {result.meta.duration_sec:.1f}s",
        f"  ROI 配置  {result.roi_profile.name}  {result.roi_profile.roi.model_dump()}",
        "",
        "── 性能 ────────────────────────────────────────────",
        f"  总耗时    {m['elapsed_sec']}s   实时倍率 {m['realtime_factor']}x",
        f"  抽帧      {m['frames_sampled']} 帧（门控丢弃 {m['frames_gated_out']}，"
        f"OCR {m['frames_ocred']}）",
        f"  OCR      单帧均值 {m['ocr_avg_ms']}ms",
        f"  峰值内存  {m['peak_memory_mb']}MB   CPU {m['cpu_count']} 核",
        "",
        "── 事件 ────────────────────────────────────────────",
    ]
    if not result.events:
        lines.append("  未识别到事件")
    else:
        lines.append(f"  {'时间':>8}  {'类型':<12} {'置信度':>6}  {'合并':>4}  原文")
        for event in result.events:
            lines.append(
                f"  {event.timestamp:>8.2f}  {event.event_type:<12} "
                f"{event.confidence:>6.3f}  {event.merged_count:>4}  {event.raw_text}"
            )
    if result.errors:
        lines.append("")
        lines.append(f"── 错误（{len(result.errors)} 条）─────────────────────────")
        for err in result.errors[:10]:
            lines.append(f"  {err}")
    lines.append("")
    lines.append(f"  输出目录  {result.output_dir}")
    return "\n".join(lines)


def markdown_section(result: AnalyzeResult, title: str = "") -> str:
    m = result.metrics.as_dict()
    rows = [
        f"### {title or result.meta.path}",
        "",
        "| 项 | 实测值 |",
        "| --- | --- |",
        f"| 分辨率 | {result.meta.display_size[0]}×{result.meta.display_size[1]} |",
        f"| 时长 | {result.meta.duration_sec:.1f}s |",
        f"| 抽帧数 | {m['frames_sampled']} |",
        f"| 门控丢弃 | {m['frames_gated_out']} |",
        f"| 实际 OCR 帧数 | {m['frames_ocred']} |",
        f"| OCR 单帧均值 | {m['ocr_avg_ms']}ms |",
        f"| 总耗时 | {m['elapsed_sec']}s（{m['realtime_factor']}× 实时） |",
        f"| 峰值内存 | {m['peak_memory_mb']}MB |",
        f"| 事件数 | {len(result.events)} |",
        "",
    ]
    if result.events:
        rows += [
            "| 时间 | 类型 | 置信度 | 合并帧数 | 原文 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for event in result.events:
            rows.append(
                f"| {event.timestamp:.2f}s | {event.event_type} | {event.confidence:.3f} "
                f"| {event.merged_count} | {event.raw_text} |"
            )
        rows.append("")
    if result.errors:
        rows += ["**错误记录**", "", "```"]
        rows += [str(e) for e in result.errors]
        rows += ["```", ""]
    return "\n".join(rows)
