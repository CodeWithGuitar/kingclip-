"""按参考视频的节奏重组自己的素材。

两种模式：
- **shape（默认）**：素材决定剪什么、总共多长；参考只提供「一刀多长」的节奏序列，
  按顺序循环并整体缩放到窗口内，因此长短交替的形状保留，但不强制镜头数一致。
- **copy**：参考几个镜头就切几刀，总长等于参考总长。素材比参考多时会把好画面丢掉，
  保留它只是为了兼容旧结果。

变速（慢动作）只在 `--slow-copy` 时做：把参考视频里疑似慢动作段的倍率
复制到对应镜头，取一半源画面放慢到原时长，成片总时长不变。
转场、特效不做（不要假装做了）。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from kingclip.audio import mix_bgm
from kingclip.clip import (
    ClipPlan,
    ClipResult,
    SegmentResult,
    concat_segments,
    cut_segment,
)
from kingclip.clip import verify as clip_verify
from kingclip.config import ClipConfig
from kingclip.detect.dedupe import Event
from kingclip.motion import expand_around_anchors, motion_curve
from kingclip.style import StyleProfile
from kingclip.video.probe import probe


class RestyleError(RuntimeError):
    """按风格重组失败。"""


@dataclass(frozen=True)
class SourceSpan:
    video: Path
    start: float
    end: float

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)


@dataclass(frozen=True)
class Slice:
    video: Path
    start: float
    duration: float
    # 这一刀对应参考视频的第几个镜头（用于慢动作复制）
    ref_shot_index: int = 0
    # 慢放倍率，1.0 表示正常速度
    speed: float = 1.0

    @property
    def end(self) -> float:
        return round(self.start + self.duration, 3)


@dataclass
class RestyleResult:
    slices: list[Slice]
    segments: list[SegmentResult] = field(default_factory=list)
    output_path: Path | None = None
    total_duration: float = 0.0
    used_ratio_of_reference: float = 0.0

    def as_dict(self) -> dict:
        return {
            "slice_count": len(self.slices),
            "output": str(self.output_path) if self.output_path else None,
            "total_duration": round(self.total_duration, 2),
            "reference_shots": len(self.slices),
            "slices": [
                {
                    "video": s.video.name,
                    "start": round(s.start, 2),
                    "duration": round(s.duration, 2),
                }
                for s in self.slices
            ],
        }


def build_spans(
    video: Path,
    duration: float,
    events: list[Event],
    *,
    pre: float = 4.0,
    post: float = 3.0,
    min_span: float = 0.5,
    merge_overlaps: bool = True,
) -> list[SourceSpan]:
    """把事件窗口展开成素材带。

    merge_overlaps=True 时合并重叠窗口；个人击杀计数路线可设 False，
    保证每次计数增长都有自己独立的前后片段。
    """
    spans: list[SourceSpan] = []
    for event in sorted(events, key=lambda e: e.timestamp):
        event_start = event.uncertain_start if event.uncertain_start is not None else event.timestamp
        event_end = event.uncertain_end if event.uncertain_end is not None else event.timestamp
        start = max(0.0, event_start - pre)
        end = min(duration, event_end + post)
        if end - start < min_span:
            continue
        if merge_overlaps and spans and start <= spans[-1].end:
            last = spans[-1]
            spans[-1] = SourceSpan(video=video, start=last.start, end=max(last.end, end))
        else:
            spans.append(SourceSpan(video=video, start=start, end=end))
    return spans


def _expand_spans(
    spans: list[SourceSpan], needed: int, min_chunk: float = 1.0
) -> list[SourceSpan]:
    """素材段少于镜头数时，把最长的段对半拆开。

    拆分的下限是 min_chunk —— 调用方应传入「最长镜头时长」。
    拆得比镜头还短的话，任何一段都装不下那个镜头，就只能截断，成片会变得很碎。
    """
    work = list(spans)
    guard = 0
    while len(work) < needed and guard < 32:
        guard += 1
        idx = max(range(len(work)), key=lambda i: work[i].duration)
        chunk = work[idx]
        if chunk.duration < max(min_chunk, 0.8) * 2:
            break
        mid = round(chunk.start + chunk.duration / 2, 3)
        work[idx:idx + 1] = [
            SourceSpan(chunk.video, chunk.start, mid),
            SourceSpan(chunk.video, mid, chunk.end),
        ]
    return work


def _stagger(spans: list[SourceSpan]) -> list[SourceSpan]:
    """把素材段交错排列，让相邻镜头在原始素材里相距足够远。

    只把长段对半拆开还不够：拆出来的两半在时间上首尾相连，
    按顺序取仍然是连续画面，观众依然看不到"切"。必须交错。
    """
    total = len(spans)
    if total <= 2:
        return list(spans)

    stride = max(1, total // 2)
    used = [False] * total
    ordered: list[SourceSpan] = []
    cursor = 0
    for _ in range(total):
        ordered.append(spans[cursor])
        used[cursor] = True
        if all(used):
            break
        cursor = (cursor + stride) % total
        while used[cursor]:
            cursor = (cursor + 1) % total
    return ordered


def slice_by_durations(
    spans: list[SourceSpan],
    durations: list[float],
    *,
    max_slices: int = 0,
    jump: bool = True,
) -> list[Slice]:
    """按给定时长序列切片段。

    jump=True（默认）：相邻镜头尽量来自**相距较远**的素材位置，形成真实的跳切。
    连续取同一段会拼成一条无缝画面，观众感受不到节奏——这是闭环验证发现的问题。
    """
    if not spans or not durations:
        return []

    targets = durations[:max_slices] if max_slices else durations
    longest = max(targets) if targets else 1.0
    work = _expand_spans(spans, len(targets), min_chunk=longest) if jump else list(spans)
    if jump:
        work = _stagger(work)

    slices: list[Slice] = []
    used = [0.0] * len(work)
    cursor = 0

    for target in targets:
        # 优先找一个「剩余足够」的素材段，保证一个目标时长 = 一个镜头
        chosen = None
        for k in range(len(work)):
            idx = (cursor + k) % len(work)
            if work[idx].duration - used[idx] >= target - 1e-6:
                chosen = idx
                break

        if chosen is None:
            # 素材不够：取剩余最多的一段，能切多少切多少，然后继续下一个镜头
            best = max(range(len(work)), key=lambda i: work[i].duration - used[i])
            available = work[best].duration - used[best]
            if available < 0.3:
                break
            span = work[best]
            slices.append(
                Slice(span.video, round(span.start + used[best], 3), round(available, 3))
            )
            used[best] += available
            cursor = best + 1
            continue

        span = work[chosen]
        slices.append(Slice(span.video, round(span.start + used[chosen], 3), target))
        used[chosen] += target
        cursor = chosen + 1

    return slices


def extend_beats(beats: list[float], until: float) -> list[float]:
    """把节拍网格按周期外推到 until 秒。

    为什么需要：BGM 是循环铺满成片的（`-stream_loop -1`），但节拍表只有参考
    视频那么长。素材比参考长时，后面几刀就"无拍可踩"——实测 5 个窗口时
    14.5s 的成片只有前 7 刀踩上，后面全偏。

    假设：音乐循环长度是节拍周期的整数倍（参考 8.0s = 16 × 0.5s，成立）。
    如果不是整数倍，循环接缝处会有一次相位跳变，外推值会偏——这一点无法从
    单次音频分析里消除，已在文档中标注为已知限制。
    """
    if not beats or until <= beats[-1]:
        return list(beats)
    if len(beats) < 2:
        return list(beats)
    period = float(np.median(np.diff(np.asarray(beats, dtype=np.float64))))
    if period <= 1e-6:
        return list(beats)

    out = list(beats)
    t = out[-1] + period
    # 上限保护：避免异常周期把列表撑爆
    while t <= until + period and len(out) < len(beats) + 10000:
        out.append(round(t, 3))
        t += period
    return out


def slice_by_rhythm(
    spans: list[SourceSpan],
    pattern: list[float],
    *,
    beats: list[float] | tuple[float, ...] = (),
    max_total: float = 0.0,
    min_shot: float = 0.45,
    min_gap: float = 0.25,
    snap_tolerance: float | None = None,
    tail_slack: float = 0.25,
) -> list[Slice]:
    """按参考的镜头时长「形状」切，总长由素材决定。

    与 slice_by_durations 的根本区别：
    - `slice_by_durations`：参考 7 个镜头就切 7 刀，总长 = 参考总长（把素材削足适履）
    - `slice_by_rhythm`：素材有多少好画面就用多少，参考只提供「一刀多长」的序列，
      按顺序循环使用，因此长-短交替的形状得以保留

    一个窗口内部要切多刀时，**必须留出 min_gap 的空隙**：
    紧挨着切等于拼接连续画面，观众看不到"切"——上一轮的闭环验证已经踩过这个坑。
    短到切不动的窗口（< 平均镜头 × 1.6）整段保留，不硬劈。

    卡点必须在这里吸，不能先吸模板再切：
    模板只决定"想切多长"，真实切点还要被槽位和素材尾巴夹一次，
    提前吸附的结果到这一步全被打乱（实测吸附率 0%）。所以按**输出时间轴上的
    累计边界**去够最近的节拍。

    `tail_slack` 是尾部溢出余量：吸附值超出窗口剩余又无法前移起点时
    （典型是窗口第一刀），允许最多多取这几秒画面把切点踩上拍。默认 0.25s。
    """
    if not spans or not pattern:
        return []

    usable = [d for d in pattern if d >= min_shot]
    if not usable:
        return []
    mean_len = sum(usable) / len(usable)
    beat_list = list(beats)
    if beat_list:
        # 成片可能比参考长（素材更多），先把节拍网格外推到位
        horizon = sum(s.duration for s in spans)
        if max_total > 0:
            horizon = min(horizon, max_total)
        beat_list = extend_beats(beat_list, horizon)
    beat_arr = np.asarray(beat_list, dtype=np.float64) if beat_list else None
    if beat_arr is not None and snap_tolerance is None:
        # 容差取「半个节拍周期」：这是到最近节拍的最大可能距离，
        # 也就是"能吸的全吸上"。实测 0.15 → 38%，0.25 → 100%，时长只多 0.4s。
        period = float(np.median(np.diff(beat_arr))) if len(beat_arr) > 1 else 0.5
        snap_tolerance = min(0.25, period * 0.5)

    slices: list[Slice] = []
    total = 0.0
    out_cursor = 0.0  # 成片时间轴上的已用长度，用于对齐节拍
    pi = 0

    for span in spans:
        if span.duration < min_shot:
            continue
        budget = (max_total - total) if max_total > 0 else span.duration
        if budget < min_shot:
            break
        width = min(span.duration, budget)

        # 这个窗口按参考密度该切成几刀；同时保证每刀不短于 min_shot、间隙不小于 min_gap
        k = max(1, int(round(width / (mean_len + min_gap))))
        while k > 1 and (width / k - min_gap) < min_shot:
            k -= 1
        # 取本窗口要用的 k 个 pattern 值，整体缩放到「填满窗口」而不是照搬绝对值。
        # 照搬绝对值时，pattern 均值比槽位小就会留下巨大空档（实测素材只用上 64%）；
        # 缩放后形状（长-短比例）不变，但能吃满窗口。
        pi_before = pi
        wants = [usable[(pi + t) % len(usable)] for t in range(k)]
        gaps_total = k * min_gap if k > 1 else 0.0
        usable_total = max(width - gaps_total, k * min_shot)
        scale = usable_total / sum(wants) if sum(wants) > 0 else 1.0
        pi += k

        cursor = round(span.start, 3)
        last_end = cursor  # 本窗口内上一刀的结束位置（不含间隙），前移时不能越过它
        for shot_offset, want in enumerate(wants):
            remaining = round(span.end - cursor, 3)
            if remaining < min_shot:
                break
            # 太短切不动时（k==1）整段保留，但依然不能突破预算 width
            planned = min(width, remaining) if k == 1 else min(want * scale, remaining)
            planned = round(max(planned, min_shot), 3)
            take = planned

            if beat_arr is not None and len(beat_arr) and snap_tolerance > 0:
                target = out_cursor + take
                nearest = float(beat_arr[int(np.argmin(np.abs(beat_arr - target)))])
                snapped = round(nearest - out_cursor, 3)
                if abs(nearest - target) <= snap_tolerance and snapped >= min_shot:
                    if snapped <= remaining:
                        take = snapped
                    else:
                        # 吸附过头分两种情况，都不能直接放弃（缺陷 #14 回归）：
                        # 1) 窗口里还有余量 → 起点前移，但不得压到上一刀；
                        # 2) 窗口第一刀/余量不够 → 允许尾部少量超出窗口。
                        # 收边后窗口变短，情况 2 变多；实测 4 个漏踩的切点
                        # 离拍只有 0.08~0.15s，多取这一点画面就能踩上，
                        # 比放弃吸附、掉 5 个百分点踩拍划算。
                        shifted = round(span.end - snapped, 3)
                        if shifted >= last_end:
                            cursor = shifted
                            take = snapped
                        elif snapped - remaining <= tail_slack:
                            take = snapped
                        # 超出太多就放弃：再硬吸会把大量平静尾巴剪回来

            if take < min_shot:
                break
            slices.append(
                Slice(
                    video=span.video,
                    start=cursor,
                    duration=round(take, 3),
                    ref_shot_index=(pi_before + shot_offset) % len(usable),
                )
            )
            total += take
            out_cursor = round(out_cursor + take, 3)
            last_end = round(cursor + take, 3)
            # 下一刀从跳切间隙之后开始：没有间隙就拼成了连续画面，观众看不到"切"
            cursor = round(last_end + (min_gap if k > 1 else 0.0), 3)
            if k == 1:
                break

    return slices


def extend_tail(slices: list[Slice], target: float, *, max_extra: float = 2.5) -> list[Slice]:
    """把最后一刀延长到预算，而不是新增一刀。

    为什么要这样做：为了凑够目标时长而多塞一段画面，必然多出一个切点，
    而这个切点不在任何节拍上（实测踩拍率 88% → 62%）。
    音乐会以节拍整数倍收尾，所以**延长收尾镜头**既补齐时长，又保住整条时间轴的对齐。

    素材不够长时原样返回，宁可短一点，也不要黑帧。
    """
    if not slices or target <= 0:
        return slices
    produced = sum(s.duration for s in slices)
    short = round(target - produced, 3)
    if short <= 0.02 or short > max_extra:
        return slices

    last = slices[-1]
    try:
        source_len = probe(last.video).duration_sec
    except Exception:
        return slices
    room = round(source_len - last.end, 3)
    if room < short:
        return slices
    return [
        *slices[:-1],
        Slice(video=last.video, start=last.start, duration=round(last.duration + short, 3)),
    ]


def beat_alignment(
    slices: list[Slice], beats: list[float], *, tolerance: float = 0.06
) -> float:
    """实测切点踩在节拍上的比例。

    必须用**渲染前的真实切点**算，而不是用吸附前的计划值——
    否则报告的是"我以为吸上了"，不是"实际吸上了"。
    """
    if not slices or not beats:
        return 0.0
    beat_arr = np.asarray(beats, dtype=np.float64)
    boundaries = np.cumsum([s.duration for s in slices])
    hits = sum(
        1 for b in boundaries if float(np.min(np.abs(beat_arr - b))) <= tolerance
    )
    return round(hits / len(boundaries), 3)


def snap_durations(
    durations: list[float],
    beats: list[float],
    *,
    tolerance: float = 0.12,
    min_shot: float = 0.40,
) -> tuple[list[float], float]:
    """把镜头边界吸附到最近的节拍点。返回 (吸附后时长, 对齐率)。

    为什么需要：参考视频 86% 的切点落在鼓点上，而我们只是"照抄时长"。
    抄出来的总长一致，但每一刀不见得踩在拍上——观众感觉"不燃"就是这个原因。

    tolerance 默认 120ms：超过这个距离还硬吸，会让镜头长短明显变形（看起来像卡了一下）。
    """
    if not durations or not beats:
        return list(durations), 0.0

    beat_arr = np.asarray(beats, dtype=np.float64)
    boundaries = np.cumsum(durations)

    snapped: list[float] = []
    prev = 0.0
    hits = 0
    for boundary in boundaries:
        idx = int(np.argmin(np.abs(beat_arr - boundary)))
        nearest = float(beat_arr[idx])
        target = nearest if abs(nearest - boundary) <= tolerance else float(boundary)
        if abs(nearest - boundary) <= tolerance:
            hits += 1
        length = target - prev
        if length < min_shot:  # 吸附后太短会像卡帧，放弃这一刀
            length = float(boundary) - prev
            target = float(boundary)
        snapped.append(round(length, 3))
        prev = target

    return snapped, round(hits / len(boundaries), 3)


def build_spans_motion(
    meta,
    events: list[Event],
    *,
    video: Path | None = None,
    sample_fps: float = 6.0,
    pre_max: float = 6.0,
    post_max: float = 4.0,
) -> list[SourceSpan]:
    """用运动强度决定每一波的宽度，而不是固定前后摇。

    锚点仍然是击杀播报（检测可靠），但窗口边界由画面动作量决定：
    动作落下去就收，动作还在就继续。这样才剪得进"打斗"，剪掉"走路"。
    """
    target = Path(video) if video else Path(meta.path)
    points = motion_curve(meta, sample_fps=sample_fps)
    if not points:
        return []
    windows = expand_around_anchors(
        points, [e.timestamp for e in events], pre_max=pre_max, post_max=post_max
    )
    return [SourceSpan(video=target, start=w.start, end=w.end) for w in windows]


# 参考视频开头「连续多个」短于此值的镜头视为误判（加载画面、黑屏切换）。
# 实测 hy_jinchan_triple 开头是 0.4/0.4 两个碎片，而真实长镜头是 26 秒。
# 单个短镜头是合法的快节奏剪辑，所以只有连续 2 个以上才过滤。
MIN_REFERENCE_SHOT = 0.8
MIN_CONSECUTIVE_FRAGMENTS = 2


def reference_durations(profile: StyleProfile, *, skip_tail: bool = True) -> list[float]:
    """取参考视频的镜头时长序列。

    默认丢掉最后一段：成片的最后一个镜头常被截断（视频结尾没剪干净），
    照搬会让成片以半截镜头收尾。

    同时过滤掉「开头极短镜头」：游戏录屏开头的加载画面、黑屏切换常在
    0.3~1 秒内连续跳变，会被切点检测当成真实切点。
    实测 hy_jinchan_triple 的前 0.4/0.8 秒就是这种误判，
    直接用会让成片被压成 0.4 秒一镜的碎切。
    """
    durations = list(profile.shot_durations)
    # 丢掉开头「连续多个」极短镜头：游戏录屏开头的加载/黑屏跳变
    # 会被切点检测当成真实切点，照搬会让成片变成 0.4 秒一镜的碎切。
    # 只在连续出现 MIN_CONSECUTIVE_FRAGMENTS 个以上时才判为误判——
    # 单个短镜头是合法的快节奏剪辑，不能误删。
    fragments = 0
    while (
        fragments < len(durations)
        and durations[fragments] < MIN_REFERENCE_SHOT
    ):
        fragments += 1
    if fragments >= MIN_CONSECUTIVE_FRAGMENTS:
        durations = durations[fragments:]
    if skip_tail and len(durations) > 2:
        durations = durations[:-1]
    return durations


def apply_slow_copy(slices: list[Slice], profile: StyleProfile) -> list[Slice]:
    """把参考视频里疑似慢动作段的倍率复制到成片对应镜头。纯函数。

    靠 `Slice.ref_shot_index` 找参考镜头的时间范围；只标记倍率，不改时长
    （渲染时取一半源画面放慢，输出时长保持不变）。
    """
    if not profile.slow_segments:
        return slices
    bounds = [0.0, *profile.cut_points]
    if abs(bounds[-1] - profile.duration) > 0.05:
        bounds.append(profile.duration)

    result: list[Slice] = []
    for piece in slices:
        idx = piece.ref_shot_index
        a = bounds[idx] if idx < len(bounds) - 1 else 0.0
        b = bounds[idx + 1] if idx + 1 < len(bounds) else profile.duration
        hit = next(
            (sg for sg in profile.slow_segments if sg.start < b and sg.end > a),
            None,
        )
        result.append(replace(piece, speed=hit.factor) if hit else piece)
    return result


def render_restyle(
    slices: list[Slice],
    clip_config: ClipConfig,
    out_dir: str | Path,
    *,
    concat: bool = True,
    bgm: Path | None = None,
    game_volume: float = 0.35,
    bgm_volume: float = 0.60,
) -> RestyleResult:
    """按切片列表渲染并拼接；给了 bgm 就把它铺上去。

    参考视频的音乐往往就是成片的灵魂，所以默认会混入（由 CLI 决定传不传）。
    游戏原声压到 0.35：保留技能打击感，又不盖住音乐。
    """
    if not slices:
        raise RestyleError("没有可用的切片：素材总时长可能短于参考视频的单个镜头")

    out_root = Path(out_dir)
    seg_dir = out_root / "segments"
    result = RestyleResult(slices=slices)

    for idx, piece in enumerate(slices):
        plan = ClipPlan(
            event_type="restyle",
            event_time=piece.start,
            start=piece.start,
            end=piece.end,
            label="",
        )
        name = f"seg_{idx:03d}_{piece.start:07.2f}s.mp4"
        path = cut_segment(piece.video, plan, seg_dir / name, clip_config, speed=piece.speed)
        meta = probe(path)
        result.segments.append(
            SegmentResult(
                plan=plan,
                path=path,
                duration=meta.duration_sec,
                has_audio=meta.has_audio,
                source_duration=meta.duration_sec,
            )
        )

    if concat:
        result.output_path = concat_segments(
            [s.path for s in result.segments], out_root / "restyled.mp4"
        )
        if bgm is not None:
            if not bgm.exists():
                raise RestyleError(f"BGM 文件不存在: {bgm}")
            has_game_audio = probe(result.output_path).has_audio
            result.output_path = mix_bgm(
                result.output_path,
                bgm,
                out_root / "restyled_bgm.mp4",
                game_volume=game_volume,
                bgm_volume=bgm_volume,
                has_game_audio=has_game_audio,
            )
        result.total_duration = probe(result.output_path).duration_sec
    else:
        result.total_duration = round(sum(s.duration for s in result.segments), 3)

    return result


def verify(result: RestyleResult, reference_total: float) -> list[str]:
    """校验：时长是否贴合参考、切点误差、音轨是否存在。"""
    problems = clip_verify(
        ClipResult(
            plans=[s.plan for s in result.segments],
            segments=result.segments,
            output_path=result.output_path,
            total_duration=result.total_duration,
        )
    )
    if reference_total > 0 and result.total_duration > 0:
        drift = abs(result.total_duration - reference_total) / reference_total
        if drift > 0.10:
            problems.append(
                f"成片 {result.total_duration:.2f}s 与参考 {reference_total:.2f}s 相差 {drift:.0%}"
                "（超过 10%，可能是素材不够长）"
            )
    return problems
