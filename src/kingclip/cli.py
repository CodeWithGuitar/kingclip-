"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from kingclip import __version__
from kingclip.config import load_pipeline_config, load_roi_profiles
from kingclip.imaging.roi import (
    crop_roi,
    draw_roi_box,
    imwrite_unicode,
    select_profile,
    upscale_for_preview,
)
from kingclip.pipeline import analyze
from kingclip.report import console_summary
from kingclip.video.probe import ProbeError, ensure_ffmpeg, probe


def _apply_overrides(cfg, args):
    updates: dict = {}
    if getattr(args, "fps", None) is not None:
        updates["fps"] = args.fps
    if getattr(args, "max_frames", None) is not None:
        updates["max_frames"] = args.max_frames
    if getattr(args, "roi_profile", None):
        updates["roi_profile"] = args.roi_profile
    if getattr(args, "roi_file", None):
        updates["roi_file"] = args.roi_file
    if getattr(args, "screenshot_mode", None):
        updates["screenshot_mode"] = args.screenshot_mode
    if getattr(args, "no_gate", False):
        updates["gate"] = cfg.gate.model_copy(update={"enabled": False})
    return cfg.model_copy(update=updates)


def cmd_probe(args) -> int:
    meta = probe(args.video)
    print(json.dumps(meta.as_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_analyze(args) -> int:
    cfg = _apply_overrides(load_pipeline_config(args.config), args)
    result = analyze(args.video, cfg, output_dir=args.out)
    if args.json:
        print(json.dumps(result.event_dicts(), ensure_ascii=False, indent=2))
    else:
        print(console_summary(result))
    return 0


def cmd_roi_preview(args) -> int:
    meta = probe(args.video)
    profiles = load_roi_profiles(load_pipeline_config(args.config))
    profile = select_profile(profiles, meta.aspect_ratio, args.roi_profile)

    out_dir = Path(args.out) if args.out else Path("out") / f"{Path(args.video).stem}_roi"
    out_dir.mkdir(parents=True, exist_ok=True)

    from kingclip.video.sampler import iter_frames

    if args.at:
        # 指定时间点：校准 ROI 时要看的是「播报出现时」的画面
        stamps = []
        for chunk in args.at.split(","):
            chunk = chunk.strip()
            if chunk:
                stamps.append(float(chunk))
        frames = []
        for stamp in stamps:
            for frame in iter_frames(meta, fps=1.0, start=stamp, max_frames=1):
                frames.append(frame)
                break
    else:
        count = max(1, args.frames)
        duration = meta.duration_sec or 1.0
        frames = list(iter_frames(meta, fps=max(0.01, count / duration), max_frames=count))

    saved = 0
    for index, frame in enumerate(frames):
        roi = crop_roi(frame.image, profile.roi)
        stem = f"frame_{index:02d}_{frame.timestamp:06.2f}s"
        full = draw_roi_box(frame.image, profile.roi)
        imwrite_unicode(out_dir / f"{stem}_full.jpg", full, 90)
        imwrite_unicode(out_dir / f"{stem}_roi.jpg", upscale_for_preview(roi), 90)
        saved += 1

    print(f"ROI 配置: {profile.name}  {profile.roi.model_dump()}")
    print(f"已导出 {saved} 组预览图到 {out_dir}")
    print("请打开 *_full.jpg 确认黄框是否框住播报文字；*_roi.jpg 是 OCR 实际看到的图像。")
    return 0


def cmd_bench_ocr(args) -> int:
    from kingclip.imaging.roi import imread_unicode
    from kingclip.ocr.engine import RapidOcrEngine

    cfg = load_pipeline_config(args.config)
    image = imread_unicode(args.image)
    if image is None:
        print(f"无法读取图片: {args.image}", file=sys.stderr)
        return 2
    engine = RapidOcrEngine(cfg.ocr)
    engine.warmup()
    first = engine.recognize(image)
    timings = []
    for _ in range(max(1, args.repeat)):
        result = engine.recognize(image)
        timings.append(result.elapsed_ms)
    timings.sort()
    p50 = timings[len(timings) // 2]
    p95 = timings[min(len(timings) - 1, int(len(timings) * 0.95))]
    print(f"图像尺寸 : {image.shape[1]}x{image.shape[0]}")
    print(f"模型加载 : {engine.init_elapsed_ms}ms")
    print(f"首帧     : {first.elapsed_ms:.1f}ms")
    print(f"稳态     : mean {sum(timings) / len(timings):.1f}ms  p50 {p50:.1f}ms  p95 {p95:.1f}ms")
    print(f"识别文本 : {first.texts}")
    return 0


def cmd_evaluate(args) -> int:
    from kingclip.config import load_keywords_config
    from kingclip.evaluate import AnnotationError, evaluate, load_negative_videos

    cfg = load_pipeline_config(args.config)
    try:
        negative_videos = load_negative_videos(args.negatives) if args.negatives else []
        report = evaluate(
            annotations=args.annotations,
            predictions_dir=args.pred,
            keywords=load_keywords_config(cfg),
            dedupe_config=cfg.dedupe,
            tolerance=args.tolerance,
            collapse_gt=not args.no_collapse_gt,
            negative_videos=negative_videos,
        )
    except AnnotationError as exc:
        print(f"标注错误: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return 0

    print()
    print("── 汇总 ────────────────────────────────────────────")
    print(f"  评估视频 {len(report.videos)}（纯负样本 {report.negative_videos}）")
    print(f"  标注事件（折叠后） {report.tp + report.fn}")
    print(f"  命中 / 漏检 / 误报 / 重复  {report.tp} / {report.fn} / {report.fp} / {report.dup}")
    print(f"  Precision {report.precision:.4f}   Recall {report.recall:.4f}   F1 {report.f1:.4f}")
    print(f"  漏检率 {report.miss_rate:.4f}   重复率 {report.duplicate_rate:.4f}")
    print()
    print("── 分片 ────────────────────────────────────────────")
    for video in report.videos:
        flag = "  [无预测结果]" if video.missing_prediction else ""
        print(f"  {video.video:<28} TP={video.tp} FN={video.fn} FP={video.fp} DUP={video.dup}{flag}")
        for row in video.rows:
            mark = "✓" if row.hit else "✗"
            detail = f"偏移 {row.offset:+.2f}s" if row.hit else "漏检"
            print(
                f"      {mark} {row.gt.event_type:<12} 标注 {row.gt.start:6.2f}s  {detail}"
            )
        for event in video.false_positives:
            print(f"      ! 误报 {event.event_type:<12} @{event.timestamp:.2f}s  {event.raw_text}")
        for event in video.duplicates:
            print(f"      ~ 重复 {event.event_type:<12} @{event.timestamp:.2f}s")

    out_path = Path(args.save)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md_path = out_path.with_suffix(".md")
    md_path.write_text(report.to_markdown(), encoding="utf-8")
    print()
    print(f"  报告已写入 {out_path}")
    print(f"  摘要已写入 {md_path}")
    return 0


def cmd_dataset(args) -> int:
    from kingclip.dataset import Issue, audit, load_all_annotations, scan_samples, write_skeleton
    from kingclip.evaluate import AnnotationError, load_negative_videos

    samples, sample_issues = scan_samples(args.samples)
    rows, ann_issues = load_all_annotations(args.annotations)
    negative_videos = []
    negative_issues = []
    if args.negatives:
        try:
            negative_videos = load_negative_videos(args.negatives)
        except AnnotationError as exc:
            negative_issues.append(Issue("error", Path(args.negatives).name, str(exc)))
    report = audit(
        samples,
        rows,
        extra_issues=sample_issues + ann_issues + negative_issues,
        negative_videos=negative_videos,
        min_videos=args.min_videos,
        min_events=args.min_events,
    )

    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print()
        print("── 数据集概况 ──────────────────────────────────────")
        print(f"  样本数        {len(report.samples)}（目标 ≥{report.min_videos}）")
        print(f"  已分类样本    {len(report.annotated_videos)}")
        print(f"  纯负样本      {len(report.negative_videos)}")
        print(f"  标注事件数    {len(report.rows)}（目标 ≥{report.min_events}）")
        total = sum(s.duration for s in report.samples)
        print(f"  总时长        {total:.1f}s")
        print(f"  可否做基线    {'是' if report.ready() else '否'}")

        if report.coverage():
            print()
            print("── 覆盖度（分辨率×帧率）────────────────────────────")
            for key, count in report.coverage().items():
                print(f"  {key:<20} {count}")

        if report.per_type():
            print()
            print("── 事件类型分布 ────────────────────────────────────")
            for key, count in report.per_type().items():
                print(f"  {key:<16} {count}")

        for label, items in (("错误", report.errors), ("警告", report.warnings)):
            if not items:
                continue
            print()
            print(f"── {label}（{len(items)}）─────────────────────────────────")
            for issue in items[:20]:
                print(f"  [{issue.level}] {issue.video}: {issue.message}")
            if len(items) > 20:
                print(f"  … 另有 {len(items) - 20} 条")

    if args.init:
        count = write_skeleton(args.init, samples, rows, negative_videos=negative_videos)
        print()
        print(f"  已生成待标注骨架 {args.init}（{count} 个样本待填）")
        print("  填完时间与事件类型后再用 kingclip evaluate 评估")
    return 0


def cmd_clip(args) -> int:
    from kingclip.clip import ClipError, load_events, render, verify

    cfg = load_pipeline_config(args.config)
    clip_updates: dict = {}
    if args.pre is not None:
        clip_updates["default_pre"] = args.pre
    if args.post is not None:
        clip_updates["default_post"] = args.post
    if args.no_merge:
        clip_updates["merge_overlap"] = False
    if args.max_total is not None:
        clip_updates["max_total_sec"] = args.max_total
    if args.no_subtitles:
        clip_updates["subtitle"] = cfg.clip.subtitle.model_copy(update={"enabled": False})
    elif args.font:
        clip_updates["subtitle"] = cfg.clip.subtitle.model_copy(update={"font_name": args.font})
    if clip_updates:
        cfg = cfg.model_copy(
            update={"clip": cfg.clip.model_copy(update=clip_updates)}
        )

    events_path = args.events or f"out/{Path(args.video).stem}/events.json"
    try:
        events = load_events(events_path)
    except ClipError as exc:
        print(f"{exc}\n可先运行: kingclip analyze {args.video}", file=sys.stderr)
        return 2
    if not events:
        print("事件文件里没有任何事件，无可裁剪内容", file=sys.stderr)
        return 2

    out_dir = args.out or f"out/{Path(args.video).stem}/clips"
    try:
        result = render(args.video, events, cfg.clip, out_dir, concat=not args.no_concat)
    except ClipError as exc:
        print(f"裁剪失败: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print()
        print("── 片段 ────────────────────────────────────────────")
        for seg in result.segments:
            plan = seg.plan
            print(
                f"  {plan.start:6.2f}-{plan.end:6.2f}s  {plan.event_type:<14} "
                f"时长 {seg.duration:5.2f}s  误差 {seg.duration_error:.2f}s  "
                f"{'有音轨' if seg.has_audio else '无音轨'}"
            )
        print()
        print(f"  拼接成片  {result.output_path or '（未拼接）'}")
        print(f"  总时长    {result.total_duration:.2f}s")

        problems = verify(result)
        if problems:
            print()
            print(f"── 校验未通过（{len(problems)}）─────────────────────────")
            for item in problems:
                print(f"  ! {item}")
        else:
            print("  校验通过：切点误差、音画同步、编码均达标")

    report = Path(out_dir) / "clip_report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        json.dumps(result.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0 if not verify(result) else 1


def _lan_ips() -> list[str]:
    """列出本机局域网 IPv4，供手机访问使用。"""
    import socket

    ips: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    if not ips:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            ips.append(sock.getsockname()[0])
            sock.close()
        except OSError:
            pass
    return ips


def cmd_web(args) -> int:
    """一条命令起服务并自动打开浏览器 —— 这是交付给普通用户的入口。"""
    import threading
    import webbrowser

    try:
        import uvicorn
        from web.app import create_app
    except ImportError as exc:
        print(
            f"缺少 Web 依赖：{exc}\n请先安装：pip install -e \".[web]\"", file=sys.stderr
        )
        return 2

    host = args.host
    port = args.port
    # 云端部署会注入 PORT；此时必须监听 0.0.0.0，否则反向代理进不来。
    env_port = os.environ.get("PORT", "").strip()
    if env_port.isdigit():
        port = int(env_port)
        host = "0.0.0.0"
    # 0.0.0.0 时浏览器不能访问 0.0.0.0，要换成局域网 IP 才能给手机用
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}"
    app = create_app(Path(args.data_dir) if args.data_dir else None)

    if not args.no_browser and not env_port:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    print()
    print("  KingClip 已启动")
    print(f"  地址：{url}")
    if host in ("0.0.0.0", "::"):
        for ip in _lan_ips():
            print(f"  手机访问：http://{ip}:{port}（需同一 WiFi）")
    print(f"  数据：{args.data_dir or (Path(__file__).resolve().parents[2] / 'web_runs')}")
    print("  停止：Ctrl+C")
    print()
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    except OSError as exc:
        print(f"端口 {args.port} 启动失败：{exc}\n换个端口试试：--port 8010", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已停止")
    return 0


def cmd_score(args) -> int:
    """扫描观战/回放录屏的顶部比分，导出击杀时刻。

    这一步和 `analyze` 是两套独立锚点：analyze 找播报文字，score 找比分数字。
    观战视角不显示播报，只能靠比分。
    """
    from kingclip.scoreboard import ScoreboardError, ScoreRect, scan_scoreboard

    meta = probe(args.video)
    rect = None
    if args.rect:
        parts = args.rect.split(",")
        if len(parts) != 4:
            print("--rect 需要 4 个逗号分隔的数字，如 0.648,0.112,0.084,0.058",
                  file=sys.stderr)
            return 2
        try:
            rect = ScoreRect(*(float(v) for v in parts))
        except ValueError:
            print("--rect 里有非数字，请检查", file=sys.stderr)
            return 2

    try:
        scan = scan_scoreboard(
            meta,
            fps=args.fps,
            rect=rect,
            max_frames=args.max_frames,
            min_read_ratio=args.min_read_ratio,
            use_det=args.use_det,
        )
    except ScoreboardError as exc:
        print(f"比分扫描失败: {exc}", file=sys.stderr)
        return 2

    if not args.json:
        first = scan.marks[0].score
        last = scan.marks[-1].score
        print()
        print("── 比分锚点 ────────────────────────────────────────")
        print(f"  视频      {meta.duration_sec:.1f}s  {meta.width}×{meta.height}")
        r = scan.rect
        print(f"  比分区域  x {r.x:.3f}  y {r.y:.3f}  w {r.w:.3f}  h {r.h:.3f}")
        print(f"  扫描      {scan.frames} 帧 @{args.fps:g}fps，读到 {scan.reads} 帧"
              f"（{scan.read_ratio:.1%}）")
        print(f"  计数变化  {sum(m.change_count for m in scan.marks)} 次 / "
              f"{len(scan.marks)} 个区间，首 {first[0]}vs{first[1]}"
              f" → 末 {last[0]}vs{last[1]}")
        shown = ", ".join(
            (
                f"{m.uncertain_start:.2f}–{m.uncertain_end:.2f}s(待复核)"
                if m.needs_review and m.uncertain_start is not None
                and m.uncertain_end is not None
                else f"{m.timestamp:.2f}s"
            )
            for m in scan.marks[:12]
        )
        print(f"  时刻/区间 {shown}{' …' if len(scan.marks) > 12 else ''}")
        print("  提示      比分只知道「有人头」，不知道连杀档次；POV 素材优先用播报。")

    if args.save:
        path = Path(args.save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(scan.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not args.json:
            print(f"  已保存    {path}")

    if args.json:
        print(json.dumps(scan.as_dict(), ensure_ascii=False, indent=2))
    return 0


def _score_marks(args, meta, video: str, quiet: bool = False):
    """取比分击杀：优先读缓存 JSON，否则扫描并把结果缓存下来。

    长素材全片扫描要几分钟，缓存一次后续 restyle 直接复用。
    返回 None 表示扫描失败（调用方决定降级还是报错）。
    """
    from kingclip.scoreboard import ScoreboardError, load_marks, scan_scoreboard

    cache = (
        Path(args.score_file)
        if args.score_file
        else Path("out/score") / f"{Path(video).stem}.score.json"
    )
    if cache.exists():
        try:
            marks = load_marks(cache)
            if not quiet:
                print(f"  比分锚点  复用 {cache}（"
                      f"{sum(mark.change_count for mark in marks)} 次变化 / "
                      f"{len(marks)} 个区间）")
            return marks
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"  比分缓存读不了，改为重新扫描：{exc}", file=sys.stderr)

    try:
        scan = scan_scoreboard(
            meta, fps=args.score_fps, max_frames=args.score_max_frames
        )
    except ScoreboardError as exc:
        print(f"  比分扫描失败：{exc}", file=sys.stderr)
        return None

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(scan.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not quiet:
        print(f"  比分锚点  {scan.frames} 帧 / 读取率 {scan.read_ratio:.1%} / "
              f"{sum(mark.change_count for mark in scan.marks)} 次变化 / "
              f"{len(scan.marks)} 个区间（已缓存 {cache}）")
    return scan.marks  # type: ignore[return-value]


def _kill_moments(args, meta, video: str):
    """取个人击杀时刻：优先读缓存，否则扫描并缓存。"""
    from kingclip.kill_counter import (
        KillCounterError,
        load_moments,
        scan_kill_counter,
    )

    cache = (
        Path(args.kills_file)
        if args.kills_file
        else Path("out/kills") / f"{Path(video).stem}.kills.json"
    )
    if cache.exists():
        try:
            moments = load_moments(cache)
            print(f"  击杀计数  复用 {cache}（"
                  f"{sum(moment.change_count for moment in moments)} 次变化 / "
                  f"{len(moments)} 个区间）")
            return moments
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"  击杀计数缓存读不了，改为重新扫描：{exc}", file=sys.stderr)

    try:
        scan = scan_kill_counter(
            meta, fps=args.kills_fps, max_frames=args.kills_max_frames
        )
    except KillCounterError as exc:
        print(f"  击杀计数扫描失败：{exc}", file=sys.stderr)
        return None

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(scan.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"  击杀计数  {scan.frames} 帧 / 读取率 {scan.read_ratio:.1%} / "
          f"{sum(moment.change_count for moment in scan.moments)} 次变化 / "
          f"{len(scan.moments)} 个区间（已缓存 {cache}）")
    return scan.moments


def cmd_kills(args) -> int:
    """扫描右上角小剑旁的个人击杀计数，导出每次 +1 的时刻。"""
    from kingclip.kill_counter import (
        KillCounterError,
        KillRect,
        scan_kill_counter,
    )

    meta = probe(args.video)
    rect = None
    if args.rect:
        parts = args.rect.split(",")
        if len(parts) != 4:
            print("--rect 需要 4 个逗号分隔的数字（归一化坐标）", file=sys.stderr)
            return 2
        try:
            rect = KillRect(*(float(v) for v in parts))
        except ValueError:
            print("--rect 里有非数字，请检查", file=sys.stderr)
            return 2

    try:
        scan = scan_kill_counter(
            meta,
            fps=args.fps,
            rect=rect,
            max_frames=args.max_frames,
            min_read_ratio=args.min_read_ratio,
        )
    except KillCounterError as exc:
        print(f"击杀计数扫描失败: {exc}", file=sys.stderr)
        return 2

    if not args.json:
        print()
        print("── 个人击杀计数锚点 ────────────────────────────────")
        print(f"  视频      {meta.duration_sec:.1f}s  {meta.width}×{meta.height}")
        r = scan.rect
        print(f"  计数区域  x {r.x:.4f}  y {r.y:.4f}  w {r.w:.4f}  h {r.h:.4f}")
        print(f"  扫描      {scan.frames} 帧 @{args.fps:g}fps，读到 {scan.reads} 帧"
              f"（{scan.read_ratio:.1%}）")
        print(f"  计数变化  {sum(m.change_count for m in scan.moments)} 次 / "
              f"{len(scan.moments)} 个区间，计数 {scan.moments[0].count}"
              f" → {scan.moments[-1].count}")
        shown = ", ".join(
            (
                f"{m.uncertain_start:.2f}–{m.uncertain_end:.2f}s(待复核)"
                if m.needs_review and m.uncertain_start is not None
                and m.uncertain_end is not None
                else f"{m.timestamp:.2f}s"
            )
            for m in scan.moments[:12]
        )
        print(f"  时刻/区间 {shown}{' …' if len(scan.moments) > 12 else ''}")
        print("  说明      读的是小剑旁的击杀数（不是顶部 N vs M 比分）")

    if args.save:
        path = Path(args.save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(scan.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not args.json:
            print(f"  已保存    {path}")

    if args.json:
        print(json.dumps(scan.as_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_score_eval(args) -> int:
    """对比两份比分击杀表，输出时间戳误差。

    注意：这是独立方法交叉验证，不是真人标注的准确率。
    """
    from kingclip.score_eval import compare_marks
    from kingclip.scoreboard import load_marks

    pred = load_marks(args.pred)
    truth = load_marks(args.truth)
    report = compare_marks(pred, truth, tolerance=args.tolerance)

    if not args.json:
        print()
        print("── 比分锚点误差（独立方法交叉验证，非真人标注） ──")
        print(f"  容差      {args.tolerance:.2f}s")
        print(f"  真值/预测 {len(truth)} / {len(pred)}")
        print(f"  匹配      {len(report.matched)}（匹配率 {report.match_rate:.1%}）")
        print(f"  误差      均值 {report.mean_error:.3f}s  中位 {report.median_error:.3f}s"
              f"  P90 {report.p90_error:.3f}s  最大 {report.max_error:.3f}s")
        print(f"  仅预测/仅真值 {len(report.pred_only)} / {len(report.truth_only)}")
        worst = sorted(report.matched, key=lambda m: -m.error)[:5]
        if worst:
            print("  最大偏差  " + ", ".join(
                f"预测 {m.pred.timestamp:.2f}s / 真值 {m.truth.timestamp:.2f}s"
                f" (差 {m.error:.2f}s)"
                for m in worst
            ))
        print("  提示      差异大的时刻必须抽帧目视核对；此结果不能当产品准确率。")

    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_style(args) -> int:
    from kingclip.style import StyleError, analyze_style, summarize

    try:
        profile = analyze_style(args.video, sample_fps=args.sample_fps)
    except StyleError as exc:
        print(f"分析失败: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(profile.as_dict(), ensure_ascii=False, indent=2))
    else:
        print()
        print("── 参考视频风格 ────────────────────────────────────")
        for line in summarize(profile).splitlines():
            print(f"  {line}")
        print(f"  切点：{', '.join(f'{t:.2f}s' for t in profile.cut_points[:12])}"
              f"{' …' if len(profile.cut_points) > 12 else ''}")

    out = args.out or f"out/style/{Path(args.video).stem}.style.json"
    profile.to_json(out)
    print(f"\n  已保存 {out}")
    return 0


def cmd_restyle(args) -> int:
    from kingclip.config import load_pipeline_config
    from kingclip.pipeline import analyze
    from kingclip.restyle import (
        RestyleError,
        apply_slow_copy,
        beat_alignment,
        build_spans,
        extend_beats,
        reference_durations,
        render_restyle,
        slice_by_durations,
        slice_by_rhythm,
        snap_durations,
        verify,
    )
    from kingclip.scoreboard import marks_to_events, merge_anchors, should_use_score_anchor
    from kingclip.select import (
        build_candidates,
        dropped_seconds,
        plan_budget,
        plan_slices,
        select_best,
    )
    from kingclip.style import StyleProfile

    profile = StyleProfile.from_json(args.style)
    pattern = reference_durations(profile, skip_tail=not args.keep_tail)
    if not pattern:
        print("参考样式里没有镜头信息，请先跑 kingclip style", file=sys.stderr)
        return 2

    # copy 模式先把模板吸到节拍上；shape 模式必须留到切片时再吸，
    # 否则槽位夹一次就把吸附结果全打乱了。
    if args.rhythm == "copy" and not args.no_snap and profile.beat_times:
        pattern, _ = snap_durations(pattern, profile.beat_times)

    cfg = load_pipeline_config(args.config)
    candidates = []
    fallback_spans = []
    anchor_notes: list[str] = []
    for video in args.videos:
        if args.anchors in ("score", "kills"):
            # 纯观战素材没有播报，跑全片 OCR 只会得到 0 事件还白等几分钟；
            # 这里只取元数据，锚点全部来自数字计数。
            meta = probe(video)
            events = []
            note = "播报（未扫描，纯观战）"
        else:
            result = analyze(video, cfg, output_dir=f"out/{Path(video).stem}")
            meta = result.meta
            events = result.events
            note = f"播报（{len(events)} 个事件）"

        # 默认 broadcast/auto 都不扫描比分：auto 只在「长视频却几乎没有播报」
        # 时才启用，避免给正常素材平白加一次全片 OCR。
        need_score = args.anchors in ("score", "both") or (
            args.anchors == "auto" and should_use_score_anchor(meta, events)
        )
        if need_score:
            marks = _score_marks(args, meta, video)
            if marks is None:
                if args.anchors in ("score", "both"):
                    print("强制比分锚点失败，不静默降级；可改用 --anchors broadcast",
                          file=sys.stderr)
                    return 2
                print("  比分不可用，保留播报锚点", file=sys.stderr)
            elif args.anchors == "score":
                events = marks_to_events(marks)
                note = f"比分（{sum(mark.change_count for mark in marks)} 次变化）"
            else:
                merged = merge_anchors(events, marks)
                note = f"播报 {len(events)} + 比分 {sum(mark.change_count for mark in marks)} 次变化 → {len(merged)} 个锚点"
                events = merged
        # 用户指定的主锚点：个人击杀计数（小剑旁数字）每次 +1 就是一次击杀，
        # 直接以该时刻为中心向左右各取固定时长，不再走运动窗口/评分筛选。
        kill_spans: list = []
        if args.anchors == "kills":
            from kingclip.kill_counter import moments_to_events
            from kingclip.restyle import SourceSpan

            moments = _kill_moments(args, meta, video)
            if moments is None:
                print("强制个人击杀计数锚点失败，不静默降级", file=sys.stderr)
                return 2
            events = moments_to_events(moments)
            note = f"个人击杀计数（{sum(m.change_count for m in moments)} 次变化，"
            note += f"{len(moments)} 个区间，左{args.kill_pre}s/右{args.kill_post}s）"
            target_path = Path(video)
            for moment in moments:
                moment_start = (
                    moment.uncertain_start
                    if moment.uncertain_start is not None else moment.timestamp
                )
                moment_end = (
                    moment.uncertain_end
                    if moment.uncertain_end is not None else moment.timestamp
                )
                start = max(0.0, round(moment_start - args.kill_pre, 3))
                end = round(moment_end + args.kill_post, 3)
                kill_spans.append(SourceSpan(target_path, start, end))
        anchor_notes.append(f"{Path(video).name}: {note}")

        if args.anchors == "kills":
            # 左右定长窗口直接用，不经过候选评分（用户要的就是锚点定位置、固定左右时长）
            fallback_spans.extend(kill_spans)
            continue

        if args.select == "motion":
            found = build_candidates(
                meta, events, pre_max=args.pre, post_max=args.post
            )
            if not found:
                print(f"跳过（未识别到高光）：{video}", file=sys.stderr)
            candidates.extend(found)
        else:
            spans = build_spans(
                Path(video), meta.duration_sec, events,
                pre=args.pre, post=args.post,
            )
            if not spans:
                print(f"跳过（未识别到高光）：{video}", file=sys.stderr)
            fallback_spans.extend(spans)

    beat_arg = () if args.no_snap else profile.beat_times
    dropped = 0.0
    budget = None
    chosen: list = []
    direct_slices: list = []

    if args.anchors == "kills":
        # 用户要的就是「以击杀数 +1 为锚点，左右各取固定时长」，
        # 不再按参考节奏切碎、不做预算筛选，每个锚点一段，直接拼接。
        from kingclip.restyle import Slice

        for span in fallback_spans:
            direct_slices.append(
                Slice(video=span.video, start=span.start, duration=span.end - span.start)
            )
        direct_slices.sort(key=lambda s: (str(s.video), s.start))

    if args.anchors == "kills":
        slices = direct_slices
    elif args.select == "motion" and args.anchors != "kills":
        # 时长 = min(素材容量, 参考音乐, 手动上限)。谁卡住就报谁。
        budget = plan_budget(
            sum(c.duration for c in candidates),
            music=profile.music_sec or profile.duration,
            user_max=args.max_total,
        )
        if budget.target <= 0:
            print("所有素材都没有识别到高光，无法重组", file=sys.stderr)
            return 2

        if args.rhythm == "shape":
            chosen, slices = plan_slices(
                candidates, pattern=pattern, beats=beat_arg, target=budget.target
            )
        else:
            chosen = select_best(candidates, max_total=budget.target)
            slices = slice_by_durations(
                [c.span for c in chosen], pattern, max_slices=args.max_slices
            )
        if not chosen:
            print("所有素材都没有识别到高光，无法重组", file=sys.stderr)
            return 2
        dropped = dropped_seconds(candidates, chosen)
    else:
        chosen = []
        spans = fallback_spans
        if not spans:
            print("所有素材都没有识别到高光，无法重组", file=sys.stderr)
            return 2
        slices = (
            slice_by_rhythm(spans, pattern, beats=beat_arg, max_total=args.max_total)
            if args.rhythm == "shape"
            else slice_by_durations(spans, pattern, max_slices=args.max_slices)
        )

    if not slices:
        print("切不出任何片段：素材时间太短或预算太小", file=sys.stderr)
        return 2

    slow_count = 0
    if args.slow_copy:
        slices = apply_slow_copy(slices, profile)
        slow_count = sum(1 for s in slices if s.speed > 1.0)

    bgm_path = None
    out_root = args.out or "out/restyled"
    if args.bgm == "reference":
        from kingclip.audio import BgmError, extract_audio

        ref = Path(profile.source)
        if not ref.exists():
            print(f"参考视频已不在原路径（{profile.source}），跳过 BGM", file=sys.stderr)
        else:
            try:
                bgm_path = extract_audio(ref, Path(out_root) / "bgm.m4a")
            except BgmError as exc:
                print(f"提取参考音轨失败，跳过 BGM：{exc}", file=sys.stderr)

    try:
        result = render_restyle(
            slices, cfg.clip, out_root,
            bgm=bgm_path,
            game_volume=args.game_volume,
            bgm_volume=args.bgm_volume,
        )
    except RestyleError as exc:
        print(f"重组失败: {exc}", file=sys.stderr)
        return 2

    planned = round(sum(s.duration for s in slices), 3)
    ref_total = sum(pattern)
    got_mean = planned / len(slices) if slices else 0.0
    ref_mean = ref_total / len(pattern) if pattern else 0.0
    # 成片可能比参考长，比对时要用外推后的节拍表，否则后半段会被误判为"没踩上"
    alignment = (
        beat_alignment(slices, extend_beats(list(profile.beat_times), planned))
        if profile.beat_times
        else 0.0
    )

    print()
    print("── 重组结果 ────────────────────────────────────────")
    for line in anchor_notes:
        print(f"  锚点      {line}")
    if budget is not None:
        print(f"  时长预算  {budget.target:.1f}s（{budget.label}）")
    if args.select == "motion" and chosen:
        print(f"  候选高光  {len(candidates)} 段 / {sum(c.duration for c in candidates):.1f}s")
        print(
            f"  入选      {len(chosen)} 段 / {sum(c.duration for c in chosen):.1f}s"
            f"（丢弃 {dropped:.1f}s）"
        )
    if args.anchors == "kills":
        print(f"  左右时长  左 {args.kill_pre:.1f}s / 右 {args.kill_post:.1f}s，"
              f"每段 {args.kill_pre + args.kill_post:.1f}s")
        print("  说明      每个击杀数 +1 一段，不按参考节奏切碎")
    elif len(pattern) > 1:
        print(f"  参考节奏  {len(pattern)} 刀，平均 {ref_mean:.2f}s/刀")
    else:
        print("  参考节奏  无切点，整段输出（没有节奏信息可迁移）")
    print(f"  成片      {len(slices)} 刀，平均 {got_mean:.2f}s/刀，共 {planned:.2f}s")
    print(f"  输出      {result.output_path}")
    if profile.beat_times and args.anchors != "kills":
        print(f"  卡点      实测切点踩拍 {alignment:.0%}（参考自身 {profile.beat_aligned_ratio:.0%}）")
    print(f"  背景音乐  {'参考视频原声' if bgm_path else '无（仅游戏原声）'}")
    if args.slow_copy:
        print(f"  慢动作    {slow_count} 刀复制倍率（共 {len(profile.slow_segments)} 段疑似）")

    problems = verify(result, planned)
    if problems:
        print("  ⚠ " + "；".join(problems))
    else:
        print("  校验通过：切点误差、时长一致性与音轨正常")

    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kingclip", description="KingClip 高光识别引擎")
    parser.add_argument("--version", action="version", version=f"kingclip {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("analyze", help="分析录屏，输出事件 JSON")
    p.add_argument("video")
    p.add_argument("-o", "--out", help="输出目录，默认 out/<视频名>")
    p.add_argument("-c", "--config", help="流水线配置文件，默认 configs/default.yaml")
    p.add_argument("--fps", type=float, help="抽帧率，覆盖配置")
    p.add_argument("--max-frames", type=int, help="最多处理多少帧（调试用）")
    p.add_argument("--roi-profile", help="指定 ROI 配置名")
    p.add_argument("--roi-file", help="指定 ROI 配置文件")
    p.add_argument("--screenshot-mode", choices=["roi", "frame"])
    p.add_argument("--no-gate", action="store_true", help="关闭文字门控（全帧 OCR，慢）")
    p.add_argument("--json", action="store_true", help="只输出事件 JSON")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("probe", help="只读取视频元数据")
    p.add_argument("video")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("roi-preview", help="导出 ROI 裁剪预览图，用于校准配置")
    p.add_argument("video")
    p.add_argument("--frames", type=int, default=6)
    p.add_argument("--at", help="指定时间点（秒），逗号分隔，如 7.5,12,30")
    p.add_argument("-o", "--out")
    p.add_argument("-c", "--config")
    p.add_argument("--roi-profile")
    p.set_defaults(func=cmd_roi_preview)

    p = sub.add_parser("bench-ocr", help="测量单张图的 OCR 耗时")
    p.add_argument("image")
    p.add_argument("--repeat", type=int, default=5)
    p.add_argument("-c", "--config")
    p.set_defaults(func=cmd_bench_ocr)

    p = sub.add_parser("evaluate", help="用人工标注评估识别效果，算 P/R/F1")
    p.add_argument("--annotations", required=True, help="标注 CSV 路径（允许只有表头，供全负样本集使用）")
    p.add_argument("--negatives", help="纯负样本清单：每行一个视频文件名")
    p.add_argument("--pred", required=True, help="预测结果目录（内含 <视频名>/events.json）")
    p.add_argument("--tolerance", type=float, default=3.0, help="时间容差（秒），默认 3.0")
    p.add_argument(
        "--no-collapse-gt",
        action="store_true",
        help="不对标注做级联折叠（标注本身已是每场战斗一条时使用）",
    )
    p.add_argument("--save", default="out/eval/report.json", help="报告输出路径")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.add_argument("-c", "--config")
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser("dataset", help="审计样本与标注：一致性、覆盖度、规模")
    p.add_argument("--samples", default="data/samples", help="样本视频目录")
    p.add_argument("--annotations", default="data/annotations", help="标注 CSV 目录")
    p.add_argument("--negatives", help="纯负样本清单：每行一个无目标事件的视频文件名")
    p.add_argument("--init", help="为未分类样本生成待填骨架 CSV")
    p.add_argument("--min-videos", type=int, default=10)
    p.add_argument("--min-events", type=int, default=50)
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.set_defaults(func=cmd_dataset)

    p = sub.add_parser("clip", help="按事件裁出高光片段并拼接成片（V0.2）")
    p.add_argument("video")
    p.add_argument("--events", help="events.json 路径，默认 out/<视频名>/events.json")
    p.add_argument("-o", "--out", help="输出目录，默认 out/<视频名>/clips")
    p.add_argument("--pre", type=float, help="前摇秒数，覆盖配置")
    p.add_argument("--post", type=float, help="后摇秒数，覆盖配置")
    p.add_argument("--max-total", type=float, help="成片总时长上限（秒）")
    p.add_argument("--no-merge", action="store_true", help="不合并重叠片段")
    p.add_argument("--no-concat", action="store_true", help="只裁片段，不拼接")
    p.add_argument("--no-subtitles", action="store_true", help="不烧录事件标题字幕")
    p.add_argument("--font", help="字幕字体名，如 Source Han Sans SC")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.add_argument("-c", "--config")
    p.set_defaults(func=cmd_clip)

    p = sub.add_parser(
        "score", help="扫描观战/回放录屏的顶部比分，导出击杀时刻（播报之外的第二套锚点）"
    )
    p.add_argument("video")
    p.add_argument("--fps", type=float, default=2.0, help="比分扫描帧率（默认 2.0）")
    p.add_argument("--max-frames", type=int, default=0, help="最多扫几帧，0=全片")
    p.add_argument("--rect", help="手动指定比分区域 x,y,w,h（归一化，逗号分隔）")
    p.add_argument("--min-read-ratio", type=float, default=0.5,
                   help="读取率低于此值判定失败（默认 0.5）")
    p.add_argument("--use-det", action="store_true",
                   help="走完整 OCR 检测层（慢但路径独立），用于生成交叉验证真值")
    p.add_argument("--save", help="把扫描结果存成 JSON，供 restyle --score-file 复用")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser(
        "kills", help="扫描右上角小剑旁的个人击杀计数，导出每次 +1 的时刻"
    )
    p.add_argument("video")
    p.add_argument("--fps", type=float, default=2.0, help="扫描帧率（默认 2.0）")
    p.add_argument("--max-frames", type=int, default=0, help="最多扫几帧，0=全片")
    p.add_argument("--rect", help="手动指定计数区域 x,y,w,h（归一化，逗号分隔）")
    p.add_argument("--min-read-ratio", type=float, default=0.3,
                   help="读取率低于此值判定失败（默认 0.3）")
    p.add_argument("--save", help="把结果存成 JSON，供 restyle --kills-file 复用")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.set_defaults(func=cmd_kills)

    p = sub.add_parser(
        "score-eval", help="对比两份比分击杀表，算时间戳误差（独立方法交叉验证）"
    )
    p.add_argument("--pred", required=True, help="被测结果 JSON（kingclip score --save）")
    p.add_argument("--truth", required=True, help="独立真值 JSON（更高帧率 + 完整检测层）")
    p.add_argument("--tolerance", type=float, default=0.75, help="匹配容差（默认 0.75s）")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.set_defaults(func=cmd_score_eval)

    p = sub.add_parser("style", help="分析参考视频的剪辑节奏（切点/镜头时长/BPM）")
    p.add_argument("video")
    p.add_argument("-o", "--out", help="样式文件输出路径")
    p.add_argument("--sample-fps", type=float, default=8.0, help="切点检测的采样帧率")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.set_defaults(func=cmd_style)

    p = sub.add_parser("restyle", help="按参考视频的节奏重组自己的素材")
    p.add_argument("videos", nargs="+", help="自己的录屏（可多段）")
    p.add_argument("--style", required=True, help="参考样式 JSON（kingclip style 产出）")
    p.add_argument("-o", "--out", help="输出目录")
    p.add_argument("--select", choices=["motion", "event"], default="motion",
                   help="选段方式：motion=按运动强度定宽度（默认），event=固定前后摇")
    p.add_argument("--pre", type=float, default=6.0, help="向前最多保留秒数")
    p.add_argument("--post", type=float, default=4.0, help="向后最多保留秒数")
    p.add_argument("--rhythm", choices=["shape", "copy"], default="shape",
                   help="shape=素材定总长、参考只定节奏（默认）；copy=照抄参考的镜头数")
    p.add_argument("--max-total", type=float, default=0.0,
                   help="成片总时长上限（秒）。默认 0 = 自动，取「素材容量」与「参考音乐时长」的较小值")
    p.add_argument("--max-slices", type=int, default=0, help="最多切几段（仅 copy 模式）")
    p.add_argument("--keep-tail", action="store_true", help="保留参考视频最后一个镜头")
    p.add_argument("--bgm", choices=["reference", "none"], default="reference",
                   help="背景音乐来源，默认取参考视频的音轨")
    p.add_argument("--bgm-volume", type=float, default=0.60, help="BGM 音量 0~2")
    p.add_argument("--game-volume", type=float, default=0.35, help="游戏原声音量 0~2")
    p.add_argument("--no-snap", action="store_true", help="不把切点吸附到节拍")
    p.add_argument("--anchors", choices=["auto", "broadcast", "score", "both", "kills"],
                   default="auto",
                   help="高光锚点来源：auto=播报够用就用播报、长片缺播报才补比分（默认）；"
                        "broadcast=只用播报；score=只认团队比分；both=两者合并；"
                        "kills=个人击杀计数（小剑旁数字），以每次+1为锚点左右定长截取")
    p.add_argument("--kill-pre", type=float, default=3.0,
                   help="kills 模式：锚点向左取多少秒（默认 3.0）")
    p.add_argument("--kill-post", type=float, default=2.0,
                   help="kills 模式：锚点向右取多少秒（默认 2.0）")
    p.add_argument("--kills-file", help="个人击杀计数 JSON（kingclip kills --save 产出），跳过全片扫描")
    p.add_argument("--kills-fps", type=float, default=2.0, help="击杀计数扫描帧率（默认 2.0）")
    p.add_argument("--kills-max-frames", type=int, default=0,
                   help="击杀计数扫描最多几帧，0=全片")
    p.add_argument("--score-file", help="比分击杀 JSON（kingclip score --save 产出），跳过全片扫描")
    p.add_argument("--score-fps", type=float, default=2.0, help="比分扫描帧率（默认 2.0）")
    p.add_argument("--score-max-frames", type=int, default=0,
                   help="比分扫描最多几帧，0=全片（大素材调试用）")
    p.add_argument("--slow-copy", action="store_true",
                   help="复制参考视频里疑似慢动作的倍率到对应镜头（成片总时长不变）")
    p.add_argument("--json", action="store_true", help="额外输出 JSON")
    p.add_argument("-c", "--config")
    p.set_defaults(func=cmd_restyle)

    p = sub.add_parser("web", help="启动图形界面（上传/剪辑/预览/导出）")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--data-dir", help="运行数据目录，默认 ./web_runs")
    p.add_argument("--host", default="127.0.0.1",
                   help="监听地址；0.0.0.0 表示允许手机等局域网设备访问")
    p.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    p.set_defaults(func=cmd_web)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    # 云端沙箱可能没有 FFmpeg：此时仍然要把 Web 界面起起来，
    # 让用户能看引导、登录、浏览预设；只有真正提交剪辑时才会报错。
    if getattr(args, "func", None) is cmd_web:
        try:
            ensure_ffmpeg()
        except ProbeError as exc:
            print(f"警告：{exc}\n剪辑与导出功能将不可用，其余界面正常。", file=sys.stderr)
    else:
        ensure_ffmpeg()
    started = time.perf_counter()
    try:
        code = args.func(args)
    except ProbeError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130
    if code == 0 and args.command == "analyze":
        print(f"[耗时 {time.perf_counter() - started:.2f}s]")
    return code
