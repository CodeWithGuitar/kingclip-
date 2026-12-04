"""滤镜与转场预设库测试。

重点不是"断言有 22 个滤镜"，而是：
1. 每个预设的 id 唯一、分组合法；
2. 每个滤镜的 FFmpeg 链非空时语法可解析（不真的编码，用 -f null 快速验证）；
3. 转场名必须在 xfade 支持的列表内；
4. 未知 id 必须安全退回，不能崩。
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from kingclip.looks import (
    LOOK_GROUPS,
    LOOKS,
    LOOKS_BY_ID,
    TRANSITION_GROUPS,
    TRANSITIONS,
    TRANSITIONS_BY_ID,
    available_xfade_transitions,
    look_filters,
    preset_payload,
    transition_name,
)

FFMPEG = shutil.which("ffmpeg")


def test_look_ids_unique():
    ids = [look.id for look in LOOKS]
    assert len(ids) == len(set(ids))


def test_transition_ids_unique():
    ids = [t.id for t in TRANSITIONS]
    assert len(ids) == len(set(ids))


def test_look_count_meets_product_requirement():
    """产品要求：滤镜数量要接近主流剪辑 App，至少 20 种。"""
    assert len(LOOKS) >= 50


def test_transition_count_meets_product_requirement():
    assert len(TRANSITIONS) >= 55


def test_every_look_has_label_and_group():
    for look in LOOKS:
        assert look.label, look.id
        assert look.group, look.id


def test_every_look_has_css_or_is_export_only():
    """前端预览可以缺失（如色散仅导出生效），但必须显式留空而不是乱填。"""
    for look in LOOKS:
        assert isinstance(look.css, str), look.id


def test_unknown_look_returns_empty_chain():
    assert look_filters("not-a-real-look") == ""


def test_original_look_has_no_filters():
    assert look_filters("original") == ""


def test_unknown_transition_is_hard_cut():
    assert transition_name("not-a-real-transition") == ""


def test_none_transition_is_hard_cut():
    assert transition_name("none") == ""


def test_circlecrop_transition_maps_to_xfade_name():
    assert transition_name("circlecrop") == "circlecrop"


def test_xfade_list_is_subset_of_supported():
    names = available_xfade_transitions()
    assert "fade" in names
    assert "circlecrop" in names
    assert len(names) >= 15


def test_preset_payload_shape():
    payload = preset_payload()
    assert set(payload) == {"looks", "transitions", "groups"}
    assert len(payload["looks"]) == len(LOOKS)
    assert len(payload["transitions"]) == len(TRANSITIONS)
    first = payload["looks"][0]
    assert set(first) == {"id", "label", "group", "css", "overlay", "description"}
    assert payload["groups"]["looks"] == list(LOOK_GROUPS)
    assert payload["groups"]["transitions"] == list(TRANSITION_GROUPS)


def test_preset_payload_has_no_filter_strings():
    """安全考虑：不把 FFmpeg 滤镜链暴露给前端，避免被当成注入面。"""
    payload = preset_payload()
    for look in payload["looks"]:
        assert "filters" not in look


@pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")
@pytest.mark.parametrize("look_id", [look.id for look in LOOKS if look.filters])
def test_filter_chain_is_executable(look_id):
    """每个滤镜链都要能被 FFmpeg 真正解析执行，不能只写在文档里。"""
    chain = LOOKS_BY_ID[look_id].filters
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=1",
        "-vf", chain, "-frames:v", "3", "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"{look_id}: {result.stderr[:200]}"


@pytest.mark.skipif(FFMPEG is None, reason="需要 ffmpeg")
@pytest.mark.parametrize("trans_id", [t.id for t in TRANSITIONS if t.id != "none"])
def test_transition_is_executable(trans_id):
    """每个转场都要能被 xfade 真正接受。"""
    trans = TRANSITIONS_BY_ID[trans_id]
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=2",
        "-f", "lavfi", "-i", "smptebars=size=160x90:rate=10:duration=2",
        "-filter_complex",
        f"[0][1]xfade=transition={trans.xfade}:duration={trans.duration}:offset=1.2[v]",
        "-map", "[v]", "-frames:v", "5", "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"{trans_id}: {result.stderr[:200]}"
