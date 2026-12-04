"""滤镜与转场预设库：前后端共用的唯一事实来源。

为什么要有这个模块：
滤镜如果只写在前端 CSS 里，导出成片时就没效果——用户会以为被坑了。
所以每个预设必须同时具备两样东西：

1. `filters`：FFmpeg 的 `-vf` 滤镜链，导出时真实生效。
2. `css`：浏览器里的近似预览，让用户在点导出前就能看到大概效果。

两者不可能像素级一致（浏览器用 sRGB 近似，FFmpeg 走 YUV 管线），
但方向必须一致：预览是冷调，导出就不能是暖调。

关于"为什么不直接用剪映同款参数"：
剪映的调色参数是它自己的 LUT 和私有实现，无法直接复制；
这里给出的是等效风格的独立实现——暖调就是提红降蓝，胶片就是压高光加颗粒，
用的是公开的调色原理，不涉及任何第三方素材或参数文件。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Look:
    """一个滤镜预设。"""

    id: str
    label: str
    group: str
    # FFmpeg -vf 滤镜链，空串表示原片直通
    filters: str
    # CSS filter 近似，用于浏览器实时预览
    css: str = ""
    # 预览时的附加叠加层（例如暗角、颗粒），用 CSS 实现
    overlay: str = ""
    description: str = ""


@dataclass(frozen=True)
class Transition:
    """一个转场预设，映射到 FFmpeg xfade 的 transition 名。"""

    id: str
    label: str
    group: str
    xfade: str
    duration: float = 0.5
    description: str = ""


# ---------------------------------------------------------------------------
# 滤镜预设
# 分组便于前端折叠：调色 / 风格 / 氛围 / 质感
# ---------------------------------------------------------------------------
LOOKS: tuple[Look, ...] = (
    # ---------- 基础 ----------
    Look(
        id="original",
        label="原片",
        group="基础",
        filters="",
        css="none",
        description="不做任何处理",
    ),
    Look(
        id="bright",
        label="提亮",
        group="基础",
        filters="eq=brightness=0.06:contrast=1.04:saturation=1.05",
        css="brightness(1.08) contrast(1.04) saturate(1.05)",
        description="整体提亮，适合暗部细节多的画面",
    ),
    Look(
        id="vivid",
        label="鲜明",
        group="基础",
        filters="eq=contrast=1.12:saturation=1.25,vibrance=intensity=0.3",
        css="contrast(1.12) saturate(1.28)",
        description="提高对比与饱和，画面更抓眼",
    ),
    Look(
        id="soft",
        label="柔和",
        group="基础",
        filters="eq=contrast=0.94:saturation=0.92:brightness=0.03,gblur=sigma=0.4",
        css="contrast(0.94) saturate(0.92) brightness(1.03) blur(0.3px)",
        description="降低锐度与对比，肤感和高光更柔和",
    ),
    Look(
        id="sharp",
        label="锐化",
        group="基础",
        filters="unsharp=5:5:0.8:5:5:0.0,eq=contrast=1.06",
        css="contrast(1.06)",
        description="强化边缘细节，适合游戏画面",
    ),

    # ---------- 调色 ----------
    Look(
        id="warm",
        label="暖阳",
        group="调色",
        filters=(
            "colorbalance=rs=0.08:gs=0.02:bs=-0.08:rm=0.05:bm=-0.05,"
            "eq=saturation=1.08:contrast=1.04"
        ),
        css="sepia(0.12) saturate(1.1) contrast(1.04) brightness(1.02)",
        description="偏暖色温，黄昏与室内场景更舒服",
    ),
    Look(
        id="cool",
        label="冷峻",
        group="调色",
        filters=(
            "colorbalance=rs=-0.07:bs=0.09:rm=-0.04:bm=0.05,"
            "eq=saturation=0.96:contrast=1.06"
        ),
        css="saturate(0.96) contrast(1.06) hue-rotate(-6deg) brightness(0.99)",
        description="偏冷色温，竞技与科技感更强",
    ),
    Look(
        id="teal_orange",
        label="青橙",
        group="调色",
        filters=(
            "colorbalance=rs=0.10:bs=-0.06:rh=0.06:bh=0.04:rm=-0.03:bm=0.05,"
            "eq=saturation=1.12:contrast=1.10"
        ),
        css="saturate(1.14) contrast(1.1) hue-rotate(-4deg)",
        description="电影常用的青橙互补配色",
    ),
    Look(
        id="film",
        label="胶片",
        group="调色",
        filters=(
            "curves=r='0/0.03 0.5/0.52 1/0.96':g='0/0.02 0.5/0.5 1/0.95':"
            "b='0/0.06 0.5/0.48 1/0.92',"
            "eq=saturation=0.9:contrast=1.08,noise=alls=8:allf=t"
        ),
        css="saturate(0.9) contrast(1.08) sepia(0.06)",
        overlay="grain",
        description="压高光、抬暗部、加细颗粒，模拟胶片",
    ),
    Look(
        id="japanese",
        label="日系",
        group="调色",
        filters=(
            "curves=r='0/0.06 0.5/0.54 1/0.98':b='0/0.08 0.5/0.53 1/0.97',"
            "eq=brightness=0.05:saturation=0.86:contrast=0.96"
        ),
        css="brightness(1.05) saturate(0.86) contrast(0.96)",
        description="低对比、淡色、微偏青，通透感",
    ),
    Look(
        id="cyber",
        label="赛博",
        group="调色",
        filters=(
            "colorbalance=rs=0.12:bs=0.14:gs=-0.06,"
            "eq=saturation=1.3:contrast=1.18,"
            "rgbashift=rh=2:bh=-2"
        ),
        css="saturate(1.32) contrast(1.18) hue-rotate(-8deg)",
        description="高饱和青紫、轻微色散，霓虹感",
    ),
    Look(
        id="noir",
        label="黑白",
        group="调色",
        filters="hue=s=0,eq=contrast=1.2:brightness=-0.02",
        css="grayscale(1) contrast(1.2)",
        description="纯黑白，强调光影结构",
    ),
    Look(
        id="faded",
        label="褪色",
        group="调色",
        filters=(
            "curves=all='0/0.10 0.5/0.52 1/0.92',"
            "eq=saturation=0.72:contrast=0.9"
        ),
        css="saturate(0.72) contrast(0.9) brightness(1.04)",
        description="低饱和、灰雾感，回忆氛围",
    ),
    Look(
        id="retro",
        label="复古",
        group="调色",
        filters=(
            "colorbalance=rs=0.10:gs=0.04:bs=-0.10,"
            "curves=all='0/0.08 0.5/0.5 1/0.9',"
            "eq=saturation=0.88:contrast=0.98"
        ),
        css="sepia(0.28) saturate(0.88) contrast(0.98)",
        description="泛黄、低对比，老照片观感",
    ),
    Look(
        id="sunset",
        label="晚霞",
        group="调色",
        filters=(
            "colorbalance=rs=0.13:gs=0.03:bs=-0.12:rh=0.10:bh=-0.06,"
            "eq=saturation=1.15:brightness=0.02"
        ),
        css="sepia(0.18) saturate(1.16) hue-rotate(-5deg) brightness(1.02)",
        description="橙红压顶，暖调氛围感",
    ),

    # ---------- 氛围 ----------
    Look(
        id="vignette",
        label="暗角",
        group="氛围",
        filters="vignette=PI/4.5,eq=contrast=1.05",
        css="contrast(1.05)",
        overlay="vignette",
        description="四角压暗，视线集中到画面中心",
    ),
    Look(
        id="dreamy",
        label="梦幻",
        group="氛围",
        filters="gblur=sigma=2.2,eq=brightness=0.06:saturation=1.1:contrast=0.92",
        css="blur(1.2px) brightness(1.06) saturate(1.1) contrast(0.92)",
        description="柔焦+提亮，适合高光时刻的慢镜头",
    ),
    Look(
        id="hdr",
        label="强对比",
        group="氛围",
        filters="eq=contrast=1.32:brightness=-0.03:saturation=1.1,unsharp=3:3:0.5",
        css="contrast(1.32) saturate(1.1) brightness(0.97)",
        description="压暗部提亮部，冲击力强",
    ),
    Look(
        id="night",
        label="夜色",
        group="氛围",
        filters="eq=brightness=-0.08:contrast=1.14:saturation=1.1,colorbalance=bs=0.06",
        css="brightness(0.92) contrast(1.14) saturate(1.1) hue-rotate(-3deg)",
        description="整体压暗偏蓝，夜战氛围",
    ),

    # ---------- 质感 ----------
    Look(
        id="grain",
        label="颗粒",
        group="质感",
        filters="noise=alls=18:allf=t+u,eq=contrast=1.05",
        css="contrast(1.05)",
        overlay="grain",
        description="明显胶片颗粒，掩盖压缩噪点",
    ),
    Look(
        id="bloom",
        label="柔光",
        group="质感",
        filters="split[a][b];[b]gblur=sigma=8[g];[a][g]blend=all_mode=screen:all_opacity=0.35",
        css="brightness(1.06) contrast(0.98)",
        description="高光溢出，梦幻光晕（导出效果强于预览）",
    ),
    Look(
        id="chroma",
        label="色散",
        group="质感",
        filters="rgbashift=rh=4:bh=-4:rv=1:bv=-1",
        css="",
        description="红蓝通道错位，故障风（仅导出生效）",
    ),
    Look(
        id="mirror",
        label="镜像",
        group="质感",
        filters="hflip",
        css="scaleX(-1)",
        description="水平翻转，规避重复画面",
    ),
)


# ---------------------------------------------------------------------------
# 转场预设
# 全部映射到 FFmpeg xfade 的真实 transition 名，共 20 种
# ---------------------------------------------------------------------------
TRANSITIONS: tuple[Transition, ...] = (
    Transition("none", "无", "基础", "none", 0.0, "硬切"),
    Transition("fade", "淡入淡出", "基础", "fade", 0.5, "黑场过渡"),
    Transition("dissolve", "溶解", "基础", "dissolve", 0.6, "交叉溶解"),
    Transition("fadeblack", "黑场", "基础", "fadeblack", 0.5, "经黑场切换"),
    Transition("fadewhite", "白闪", "基础", "fadewhite", 0.4, "经白场切换"),
    Transition("wipeleft", "左擦", "擦除", "wipeleft", 0.5, "从左向右擦除"),
    Transition("wiperight", "右擦", "擦除", "wiperight", 0.5, "从右向左擦除"),
    Transition("wipeup", "上擦", "擦除", "wipeup", 0.5, "自下而上擦除"),
    Transition("wipedown", "下擦", "擦除", "wipedown", 0.5, "自上而下擦除"),
    Transition("slideleft", "左滑", "滑动", "slideleft", 0.55, "整幅左移"),
    Transition("slideright", "右滑", "滑动", "slideright", 0.55, "整幅右移"),
    Transition("slideup", "上滑", "滑动", "slideup", 0.55, "整幅上移"),
    Transition("slidedown", "下滑", "滑动", "slidedown", 0.55, "整幅下移"),
    Transition("circlecrop", "圆形", "形状", "circlecrop", 0.7, "圆形扩散"),
    Transition("rectcrop", "矩形", "形状", "rectcrop", 0.7, "矩形扩散"),
    Transition("circleopen", "圆形开", "形状", "circleopen", 0.7, "圆形张开"),
    Transition("circleclose", "圆形合", "形状", "circleclose", 0.7, "圆形收拢"),
    Transition("radial", "径向", "形状", "radial", 0.7, "径向扫描"),
    Transition("pixelize", "像素化", "特效", "pixelize", 0.6, "马赛克过渡"),
    Transition("hblur", "模糊", "特效", "hblur", 0.6, "水平模糊过渡"),
    Transition("smoothleft", "顺滑左", "特效", "smoothleft", 0.6, "带缓动的左移"),
    Transition("zoomin", "推进", "特效", "zoomin", 0.6, "镜头推进"),
)


LOOKS_BY_ID: dict[str, Look] = {look.id: look for look in LOOKS}
TRANSITIONS_BY_ID: dict[str, Transition] = {t.id: t for t in TRANSITIONS}


def look_filters(look_id: str) -> str:
    """取滤镜链。未知 id 一律退回原片，绝不因为前端传错就崩掉渲染。"""
    look = LOOKS_BY_ID.get(look_id)
    return look.filters if look is not None else ""


def transition_name(transition_id: str, *, allow_xfade: bool = True) -> str:
    """取 xfade 的 transition 名。none 或未知返回空串表示硬切。"""
    trans = TRANSITIONS_BY_ID.get(transition_id)
    if trans is None or trans.id == "none":
        return ""
    if not allow_xfade:
        return ""
    return trans.xfade


def preset_payload() -> dict:
    """给前端的一次性载荷：滤镜 + 转场 + 分组顺序。"""
    return {
        "looks": [
            {
                "id": look.id,
                "label": look.label,
                "group": look.group,
                "css": look.css,
                "overlay": look.overlay,
                "description": look.description,
            }
            for look in LOOKS
        ],
        "transitions": [
            {
                "id": trans.id,
                "label": trans.label,
                "group": trans.group,
                "duration": trans.duration,
                "description": trans.description,
            }
            for trans in TRANSITIONS
        ],
    }


def available_xfade_transitions() -> list[str]:
    """本项目声明使用的 xfade 转场名，供测试与文档核对。"""
    return sorted({t.xfade for t in TRANSITIONS if t.id != "none"})


__all__ = [
    "LOOKS",
    "LOOKS_BY_ID",
    "TRANSITIONS",
    "TRANSITIONS_BY_ID",
    "Look",
    "Transition",
    "available_xfade_transitions",
    "look_filters",
    "preset_payload",
    "transition_name",
]
