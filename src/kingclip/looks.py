"""滤镜与转场预设库：前后端共用的唯一事实来源。

为什么要有这个模块：
滤镜如果只写在前端 CSS 里，导出成片时就没效果——用户会以为被坑了。
所以每个预设必须同时具备两样东西：

1. `filters`：FFmpeg 的 `-vf` 滤镜链，导出时真实生效。
2. `css`：浏览器里的近似预览，让用户在点导出前就看到大概效果。

两者不可能像素级一致（浏览器用 sRGB 近似，FFmpeg 走 YUV 管线），
但方向必须一致：预览是冷调，导出就不能是暖调。

关于"为什么不去 GitHub 拉现成的 LUT 包"：
- GitHub 上的 LUT 包许可证混杂（大量 CC-BY-NC 或无授权声明），商用有风险；
- FFmpeg 原生滤镜已能覆盖绝大多数风格，零外部依赖、零许可证风险；
- 真要接 LUT，只需新增一个 `lut3d=xxx.cube` 的 Look，架构不用改。

每个预设都在 tests/unit/test_looks.py 里被 FFmpeg 实际执行验证过，
不是"写在文档里但跑不起来"的参数。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Look:
    """一个滤镜预设。"""

    id: str
    label: str
    group: str
    filters: str
    css: str = ""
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
# 滤镜表：id, 名称, 分组, FFmpeg 滤镜链, CSS 近似, 预览叠加层, 说明
# 分组顺序即前端展示顺序：基础 / 电影 / 清新 / 复古 / 黑白 / 氛围 / 质感 / 色彩
# ---------------------------------------------------------------------------
_LOOK_TABLE: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    # ---------- 基础 ----------
    ("original", "原片", "基础", "", "none", "", "不做任何处理"),
    ("bright", "提亮", "基础",
     "eq=brightness=0.06:contrast=1.04:saturation=1.05",
     "brightness(1.08) contrast(1.04) saturate(1.05)", "", "整体提亮，适合暗部细节多的画面"),
    ("vivid", "鲜明", "基础",
     "eq=contrast=1.12:saturation=1.25,vibrance=intensity=0.3",
     "contrast(1.12) saturate(1.28)", "", "提高对比与饱和，画面更抓眼"),
    ("soft", "柔和", "基础",
     "eq=contrast=0.94:saturation=0.92:brightness=0.03,gblur=sigma=0.4",
     "contrast(0.94) saturate(0.92) brightness(1.03) blur(0.3px)", "", "降低锐度与对比，高光更柔和"),
    ("sharp", "锐化", "基础", "unsharp=5:5:0.8:5:5:0.0,eq=contrast=1.06",
     "contrast(1.06)", "", "强化边缘细节，适合游戏画面"),

    # ---------- 电影 ----------
    ("cinematic", "电影", "电影",
     "curves=r='0/0.04 0.5/0.53 1/0.97':b='0/0.05 0.5/0.47 1/0.93',"
     "eq=contrast=1.14:saturation=0.94,colorbalance=rs=0.05:bs=-0.04",
     "contrast(1.14) saturate(0.94) brightness(1.01)", "", "压高光抬暗部，标准电影曲线"),
    ("teal_orange", "青橙", "电影",
     "colorbalance=rs=0.10:bs=-0.06:rh=0.06:bh=0.04:rm=-0.03:bm=0.05,"
     "eq=saturation=1.12:contrast=1.10",
     "saturate(1.14) contrast(1.1) hue-rotate(-4deg)", "", "电影常用的青橙互补配色"),
    ("bleach", "漂白", "电影",
     "eq=contrast=1.35:saturation=0.45:brightness=0.04,unsharp=3:3:0.4",
     "contrast(1.35) saturate(0.45) brightness(1.04)", "", "低饱和高对比，战争片质感"),
    ("moody", "阴郁", "电影",
     "eq=brightness=-0.07:contrast=1.18:saturation=0.78,"
     "colorbalance=bs=0.10:rs=-0.05:bm=0.06",
     "brightness(0.93) contrast(1.18) saturate(0.78) hue-rotate(-5deg)", "", "压暗去饱和偏冷，压抑氛围"),
    ("blockbuster", "大片", "电影",
     "eq=contrast=1.24:saturation=1.18:brightness=0.01,vibrance=intensity=0.4,"
     "unsharp=3:3:0.5",
     "contrast(1.24) saturate(1.2) brightness(1.01)", "", "强对比高饱和，商业片观感"),
    ("noir_film", "黑色电影", "电影",
     "hue=s=0.15,eq=contrast=1.4:brightness=-0.05,"
     "curves=all='0/0.02 0.5/0.46 1/0.94'",
     "grayscale(0.85) contrast(1.4) brightness(0.95)", "", "高反差近黑白，硬光阴影"),

    # ---------- 清新 ----------
    ("japanese", "日系", "清新",
     "curves=r='0/0.06 0.5/0.54 1/0.98':b='0/0.08 0.5/0.53 1/0.97',"
     "eq=brightness=0.05:saturation=0.86:contrast=0.96",
     "brightness(1.05) saturate(0.86) contrast(0.96)", "", "低对比淡色微偏青，通透感"),
    ("fresh", "清新", "清新",
     "eq=brightness=0.07:saturation=1.05:contrast=0.98,colorbalance=gs=0.03:bs=0.02",
     "brightness(1.07) saturate(1.05) contrast(0.98)", "", "提亮加一点绿，户外场景清爽"),
    ("pastel", "柔彩", "清新",
     "eq=brightness=0.09:saturation=0.82:contrast=0.9,"
     "curves=all='0/0.10 0.5/0.54 1/0.95'",
     "brightness(1.09) saturate(0.82) contrast(0.9)", "", "低对比高明度，粉彩观感"),
    ("milky", "奶油", "清新",
     "eq=brightness=0.10:saturation=0.88:contrast=0.92,"
     "colorbalance=rs=0.05:gs=0.03:bs=-0.03",
     "brightness(1.1) saturate(0.88) contrast(0.92) sepia(0.08)", "", "暖白奶油色调"),
    ("airy", "通透", "清新",
     "eq=brightness=0.05:contrast=1.06:saturation=0.98,unsharp=3:3:0.3",
     "brightness(1.05) contrast(1.06) saturate(0.98)", "", "轻微提亮加锐，画面干净"),

    # ---------- 复古 ----------
    ("film", "胶片", "复古",
     "curves=r='0/0.03 0.5/0.52 1/0.96':g='0/0.02 0.5/0.5 1/0.95':"
     "b='0/0.06 0.5/0.48 1/0.92',eq=saturation=0.9:contrast=1.08,noise=alls=8:allf=t",
     "saturate(0.9) contrast(1.08) sepia(0.06)", "grain", "压高光抬暗部加细颗粒，模拟胶片"),
    ("retro", "复古", "复古",
     "colorbalance=rs=0.10:gs=0.04:bs=-0.10,curves=all='0/0.08 0.5/0.5 1/0.9',"
     "eq=saturation=0.88:contrast=0.98",
     "sepia(0.28) saturate(0.88) contrast(0.98)", "", "泛黄低对比，老照片观感"),
    ("sepia", "棕褐", "复古",
     "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131,"
     "eq=contrast=1.05",
     "sepia(0.85) contrast(1.05)", "", "经典棕褐色调"),
    ("vhs", "录像带", "复古",
     "eq=saturation=1.15:contrast=1.1,colorbalance=rs=0.08:bs=-0.06,"
     "rgbashift=rh=2:bh=-2,noise=alls=14:allf=t",
     "saturate(1.15) contrast(1.1) hue-rotate(-4deg)", "grain", "色偏加色散加噪点，老录像带"),
    ("polaroid", "拍立得", "复古",
     "curves=all='0/0.12 0.5/0.54 1/0.92',eq=saturation=0.8:contrast=0.94,"
     "colorbalance=rs=0.08:gs=0.03:bs=-0.07",
     "sepia(0.22) saturate(0.8) contrast(0.94) brightness(1.05)", "", "暖黄褪色的即影即有"),
    ("oldfilm", "老电影", "复古",
     "hue=s=0.25,eq=contrast=1.2:brightness=-0.03,noise=alls=22:allf=t,vignette=PI/4",
     "grayscale(0.7) contrast(1.2) sepia(0.2)", "grain", "近黑白加重颗粒加暗角"),

    # ---------- 黑白 ----------
    ("noir", "黑白", "黑白", "hue=s=0,eq=contrast=1.2:brightness=-0.02",
     "grayscale(1) contrast(1.2)", "", "纯黑白，强调光影结构"),
    ("mono", "单色", "黑白", "hue=s=0,eq=contrast=1.04:brightness=0.03",
     "grayscale(1) contrast(1.04) brightness(1.03)", "", "柔和黑白，保留灰阶层次"),
    ("silver", "银盐", "黑白",
     "hue=s=0,curves=all='0/0.02 0.35/0.28 0.7/0.76 1/0.98',eq=contrast=1.12",
     "grayscale(1) contrast(1.25)", "", "S 曲线黑白，银盐放大感"),
    ("infrared", "红外", "黑白",
     "hue=s=0,curves=all='0/0.18 0.5/0.72 1/1',eq=brightness=0.06",
     "grayscale(1) brightness(1.18) contrast(0.82)", "", "亮部泛白的红外摄影感"),

    # ---------- 氛围 ----------
    ("warm", "暖阳", "氛围",
     "colorbalance=rs=0.08:gs=0.02:bs=-0.08:rm=0.05:bm=-0.05,"
     "eq=saturation=1.08:contrast=1.04",
     "sepia(0.12) saturate(1.1) contrast(1.04) brightness(1.02)", "", "偏暖色温，黄昏室内更舒服"),
    ("cool", "冷峻", "氛围",
     "colorbalance=rs=-0.07:bs=0.09:rm=-0.04:bm=0.05,eq=saturation=0.96:contrast=1.06",
     "saturate(0.96) contrast(1.06) hue-rotate(-6deg) brightness(0.99)", "",
     "偏冷色温，竞技与科技感更强"),
    ("sunset", "晚霞", "氛围",
     "colorbalance=rs=0.13:gs=0.03:bs=-0.12:rh=0.10:bh=-0.06,"
     "eq=saturation=1.15:brightness=0.02",
     "sepia(0.18) saturate(1.16) hue-rotate(-5deg) brightness(1.02)", "", "橙红压顶，暖调氛围"),
    ("golden", "黄金时刻", "氛围",
     "colorbalance=rs=0.12:gs=0.06:bs=-0.10,"
     "eq=brightness=0.04:saturation=1.12:contrast=1.06",
     "sepia(0.2) saturate(1.12) brightness(1.04) contrast(1.06)", "", "日落前暖金光"),
    ("moonlight", "月光", "氛围",
     "colorbalance=bs=0.12:rs=-0.08,eq=brightness=-0.09:contrast=1.12:saturation=0.8",
     "brightness(0.91) contrast(1.12) saturate(0.8) hue-rotate(-8deg)", "", "冷蓝夜色，压低暖色"),
    ("neon", "霓虹", "氛围",
     "colorbalance=rs=0.10:bs=0.12:gs=-0.05,eq=saturation=1.35:contrast=1.15,"
     "vignette=PI/5",
     "saturate(1.35) contrast(1.15) hue-rotate(-10deg)", "vignette", "紫青高饱和加暗角"),
    ("fog", "雾霭", "氛围",
     "eq=contrast=0.86:brightness=0.08:saturation=0.72,gblur=sigma=1.0",
     "contrast(0.86) brightness(1.08) saturate(0.72) blur(0.5px)", "", "灰雾笼罩，低对比"),
    ("night", "夜色", "氛围",
     "eq=brightness=-0.08:contrast=1.14:saturation=1.1,colorbalance=bs=0.06",
     "brightness(0.92) contrast(1.14) saturate(1.1) hue-rotate(-3deg)", "", "压暗偏蓝，夜战氛围"),

    # ---------- 质感 ----------
    ("vignette", "暗角", "质感", "vignette=PI/4.5,eq=contrast=1.05",
     "contrast(1.05)", "vignette", "四角压暗，视线集中到画面中心"),
    ("dreamy", "梦幻", "质感",
     "gblur=sigma=2.2,eq=brightness=0.06:saturation=1.1:contrast=0.92",
     "blur(1.2px) brightness(1.06) saturate(1.1) contrast(0.92)", "", "柔焦加提亮，适合慢镜头"),
    ("bloom", "柔光", "质感",
     "split[a][b];[b]gblur=sigma=8[g];[a][g]blend=all_mode=screen:all_opacity=0.35",
     "brightness(1.06) contrast(0.98)", "", "高光溢出，梦幻光晕"),
    ("halation", "光晕", "质感",
     "split[a][b];[b]gblur=sigma=14,colorbalance=rs=0.15:bs=-0.1[g];"
     "[a][g]blend=all_mode=screen:all_opacity=0.28",
     "brightness(1.05) saturate(1.05)", "", "暖色光晕外溢，胶片高光扩散"),
    ("grain", "颗粒", "质感", "noise=alls=18:allf=t+u,eq=contrast=1.05",
     "contrast(1.05)", "grain", "明显胶片颗粒，掩盖压缩噪点"),
    ("chroma", "色散", "质感", "rgbashift=rh=4:bh=-4:rv=1:bv=-1", "", "",
     "红蓝通道错位，故障风（仅导出生效）"),
    ("glitch", "故障", "质感",
     "rgbashift=rh=6:bh=-6,noise=alls=10:allf=t,eq=contrast=1.2:saturation=1.2",
     "contrast(1.2) saturate(1.2)", "", "色散加噪点加高对比，赛博故障"),
    ("softfocus", "柔焦", "质感",
     "split[a][b];[b]gblur=sigma=5[g];[a][g]blend=all_mode=normal:all_opacity=0.45,"
     "eq=contrast=1.02",
     "blur(0.8px) contrast(1.02)", "", "保留轮廓的柔化，人物更讨喜"),
    ("mirror", "镜像", "质感", "hflip", "scaleX(-1)", "", "水平翻转，规避重复画面"),

    # ---------- 色彩 ----------
    ("cyber", "赛博", "色彩",
     "colorbalance=rs=0.12:bs=0.14:gs=-0.06,eq=saturation=1.3:contrast=1.18,"
     "rgbashift=rh=2:bh=-2",
     "saturate(1.32) contrast(1.18) hue-rotate(-8deg)", "", "高饱和青紫加轻微色散，霓虹感"),
    ("faded", "褪色", "色彩",
     "curves=all='0/0.10 0.5/0.52 1/0.92',eq=saturation=0.72:contrast=0.9",
     "saturate(0.72) contrast(0.9) brightness(1.04)", "", "低饱和灰雾感，回忆氛围"),
    ("forest", "森林", "色彩",
     "colorbalance=gs=0.10:rs=-0.06:bs=-0.04,eq=saturation=1.1:contrast=1.05",
     "saturate(1.1) contrast(1.05) hue-rotate(8deg)", "", "偏绿，自然植被场景"),
    ("ocean", "海洋", "色彩",
     "colorbalance=bs=0.14:gs=0.05:rs=-0.08,eq=saturation=1.12:contrast=1.06",
     "saturate(1.12) contrast(1.06) hue-rotate(-12deg)", "", "青蓝主导，水面与天空"),
    ("candy", "糖果", "色彩",
     "colorbalance=rs=0.09:bs=0.10:gs=-0.04,eq=saturation=1.28:brightness=0.05",
     "saturate(1.28) brightness(1.05) hue-rotate(-6deg)", "", "粉紫高饱和，轻快少女感"),
    ("autumn", "秋叶", "色彩",
     "colorbalance=rs=0.12:gs=0.06:bs=-0.12,eq=saturation=1.15:contrast=1.05",
     "sepia(0.25) saturate(1.15) contrast(1.05) hue-rotate(-8deg)", "", "橙黄主调，秋天落叶"),
    ("winter", "冬雪", "色彩",
     "colorbalance=bs=0.10:rs=-0.05,eq=brightness=0.06:saturation=0.78:contrast=1.04",
     "brightness(1.06) saturate(0.78) contrast(1.04) hue-rotate(-6deg)", "", "冷白高调，雪景"),
    ("rose", "玫瑰", "色彩",
     "colorbalance=rs=0.10:bs=0.04:gs=-0.03,eq=saturation=1.14:contrast=1.04",
     "saturate(1.14) contrast(1.04) sepia(0.06)", "", "微粉偏暖，人物肤色好看"),
)


# ---------------------------------------------------------------------------
# 转场表：id, 名称, 分组, xfade 名, 建议时长, 说明
# 覆盖 FFmpeg 6.1 的 xfade 全部可用转场（none 为硬切）
# ---------------------------------------------------------------------------
_TRANSITION_TABLE: tuple[tuple[str, str, str, str, float, str], ...] = (
    ("none", "无", "基础", "none", 0.0, "硬切，直接切换"),

    ("fade", "淡入淡出", "基础", "fade", 0.5, "最常用的交叉淡化"),
    ("dissolve", "溶解", "基础", "dissolve", 0.6, "随机溶解过渡"),
    ("fadeblack", "黑场", "基础", "fadeblack", 0.5, "经黑场切换"),
    ("fadewhite", "白闪", "基础", "fadewhite", 0.4, "经白场切换"),
    ("fadegrays", "灰场", "基础", "fadegrays", 0.5, "经灰场切换"),
    ("fadefast", "快淡", "基础", "fadefast", 0.25, "快速淡化，节奏紧凑"),
    ("fadeslow", "慢淡", "基础", "fadeslow", 0.9, "缓慢淡化，抒情段落"),

    ("wipeleft", "左擦", "擦除", "wipeleft", 0.5, "从左向右擦除"),
    ("wiperight", "右擦", "擦除", "wiperight", 0.5, "从右向左擦除"),
    ("wipeup", "上擦", "擦除", "wipeup", 0.5, "自下而上擦除"),
    ("wipedown", "下擦", "擦除", "wipedown", 0.5, "自上而下擦除"),
    ("wipetl", "左上擦", "擦除", "wipetl", 0.5, "从左上角向外擦除"),
    ("wipetr", "右上擦", "擦除", "wipetr", 0.5, "从右上角向外擦除"),
    ("wipebl", "左下擦", "擦除", "wipebl", 0.5, "从左下角向外擦除"),
    ("wipebr", "右下擦", "擦除", "wipebr", 0.5, "从右下角向外擦除"),

    ("slideleft", "左滑", "滑动", "slideleft", 0.55, "整幅左移"),
    ("slideright", "右滑", "滑动", "slideright", 0.55, "整幅右移"),
    ("slideup", "上滑", "滑动", "slideup", 0.55, "整幅上移"),
    ("slidedown", "下滑", "滑动", "slidedown", 0.55, "整幅下移"),
    ("smoothleft", "顺滑左", "滑动", "smoothleft", 0.6, "带缓动的左移"),
    ("smoothright", "顺滑右", "滑动", "smoothright", 0.6, "带缓动的右移"),
    ("smoothup", "顺滑上", "滑动", "smoothup", 0.6, "带缓动的上移"),
    ("smoothdown", "顺滑下", "滑动", "smoothdown", 0.6, "带缓动的下移"),
    ("coverleft", "覆盖左", "滑动", "coverleft", 0.55, "新画面从左覆盖"),
    ("coverright", "覆盖右", "滑动", "coverright", 0.55, "新画面从右覆盖"),
    ("coverup", "覆盖上", "滑动", "coverup", 0.55, "新画面从上覆盖"),
    ("coverdown", "覆盖下", "滑动", "coverdown", 0.55, "新画面从下覆盖"),
    ("revealleft", "揭示左", "滑动", "revealleft", 0.55, "旧画面向左揭开"),
    ("revealright", "揭示右", "滑动", "revealright", 0.55, "旧画面向右揭开"),
    ("revealup", "揭示上", "滑动", "revealup", 0.55, "旧画面向上揭开"),
    ("revealdown", "揭示下", "滑动", "revealdown", 0.55, "旧画面向下揭开"),

    ("circlecrop", "圆形", "形状", "circlecrop", 0.7, "圆形扩散"),
    ("rectcrop", "矩形", "形状", "rectcrop", 0.7, "矩形扩散"),
    ("circleopen", "圆形开", "形状", "circleopen", 0.7, "圆形从中心张开"),
    ("circleclose", "圆形合", "形状", "circleclose", 0.7, "圆形向中心收拢"),
    ("vertopen", "纵向开", "形状", "vertopen", 0.65, "纵向张开"),
    ("vertclose", "纵向合", "形状", "vertclose", 0.65, "纵向收拢"),
    ("horzopen", "横向开", "形状", "horzopen", 0.65, "横向张开"),
    ("horzclose", "横向合", "形状", "horzclose", 0.65, "横向收拢"),
    ("radial", "径向", "形状", "radial", 0.7, "径向扫描"),
    ("distance", "距离", "形状", "distance", 0.7, "按距离渐显"),

    ("diagtl", "斜切左上", "切片", "diagtl", 0.6, "从左上斜向切分"),
    ("diagtr", "斜切右上", "切片", "diagtr", 0.6, "从右上斜向切分"),
    ("diagbl", "斜切左下", "切片", "diagbl", 0.6, "从左下斜向切分"),
    ("diagbr", "斜切右下", "切片", "diagbr", 0.6, "从右下斜向切分"),
    ("hlslice", "横向切片", "切片", "hlslice", 0.55, "横向条带切分"),
    ("hrslice", "横向切片反", "切片", "hrslice", 0.55, "反向横向条带"),
    ("vuslice", "纵向切片", "切片", "vuslice", 0.55, "纵向条带向上"),
    ("vdslice", "纵向切片反", "切片", "vdslice", 0.55, "纵向条带向下"),
    ("hlwind", "横向风", "切片", "hlwind", 0.55, "横向风扫"),
    ("hrwind", "横向风反", "切片", "hrwind", 0.55, "反向横向风扫"),
    ("vuwind", "纵向风", "切片", "vuwind", 0.55, "纵向风扫"),
    ("vdwind", "纵向风反", "切片", "vdwind", 0.55, "反向纵向风扫"),

    ("pixelize", "像素化", "特效", "pixelize", 0.6, "马赛克过渡"),
    ("hblur", "模糊", "特效", "hblur", 0.6, "水平模糊过渡"),
    ("zoomin", "推进", "特效", "zoomin", 0.6, "镜头推进"),
    ("squeezeh", "横向挤压", "特效", "squeezeh", 0.55, "水平挤压变形"),
    ("squeezev", "纵向挤压", "特效", "squeezev", 0.55, "垂直挤压变形"),
)


LOOKS: tuple[Look, ...] = tuple(Look(*row) for row in _LOOK_TABLE)
TRANSITIONS: tuple[Transition, ...] = tuple(Transition(*row) for row in _TRANSITION_TABLE)

LOOKS_BY_ID: dict[str, Look] = {look.id: look for look in LOOKS}
TRANSITIONS_BY_ID: dict[str, Transition] = {t.id: t for t in TRANSITIONS}

LOOK_GROUPS: tuple[str, ...] = (
    "基础", "电影", "清新", "复古", "黑白", "氛围", "质感", "色彩",
)
TRANSITION_GROUPS: tuple[str, ...] = (
    "基础", "擦除", "滑动", "形状", "切片", "特效",
)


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
        "groups": {
            "looks": list(LOOK_GROUPS),
            "transitions": list(TRANSITION_GROUPS),
        },
    }


def available_xfade_transitions() -> list[str]:
    """本项目声明使用的 xfade 转场名，供测试与文档核对。"""
    return sorted({t.xfade for t in TRANSITIONS if t.id != "none"})


__all__ = [
    "LOOKS",
    "LOOKS_BY_ID",
    "LOOK_GROUPS",
    "TRANSITIONS",
    "TRANSITIONS_BY_ID",
    "TRANSITION_GROUPS",
    "Look",
    "Transition",
    "available_xfade_transitions",
    "look_filters",
    "preset_payload",
    "transition_name",
]
