from __future__ import annotations

from pathlib import Path

from web.jobs import Job, JobClip, JobManager, JobSource


def test_restart_marks_active_jobs_interrupted_and_preserves_progress(tmp_path: Path):
    root = tmp_path / "jobs"
    manager = JobManager(root)
    job_id = "a1b2c3d4e5f6"
    work_dir = root / job_id
    work_dir.mkdir()
    source_root = root.parent / "uploads" / "batch"
    source_root.mkdir(parents=True)
    source_path = source_root / "match.mp4"
    source_path.write_bytes(b"original")
    job = Job(
        id=job_id,
        status="running",
        stage="analyzing",
        progress=37.5,
        message="正在识别",
        videos=["match.mp4"],
        source_paths=[source_path],
        sources=[JobSource(source_id="0", filename="match.mp4", duration_sec=20.0)],
        clips=[
            JobClip(
                clip_id="match:000",
                video="match.mp4",
                event_type="kill",
                label="击杀",
                timestamp=12.0,
                confidence=0.9,
                start=9.0,
                end=15.0,
                output_start=0.0,
                output_end=6.0,
            )
        ],
        work_dir=work_dir,
        submission_key="submission-1",
    )
    manager._jobs[job_id] = job
    manager._persist_job(job)
    manager.shutdown()

    restored = JobManager(root)
    try:
        recovered = restored.get(job_id)
        assert recovered is not None
        assert recovered.status == "failed"
        assert recovered.stage == "failed"
        assert recovered.progress == 37.5
        assert "服务在任务完成前重启" in recovered.error
        assert recovered.clips[0].clip_id == "match:000"
        assert recovered.source_paths == [source_path]
        assert recovered.sources[0].duration_sec == 20.0
        assert restored.get_by_submission_key("submission-1") is recovered
    finally:
        restored.shutdown()


def test_failed_job_does_not_report_completion_progress(tmp_path: Path):
    manager = JobManager(tmp_path / "jobs")
    try:
        job = Job(id="b1b2b3b4b5b6", status="running", progress=42.0)
        manager._fail(job, "处理失败")
        assert job.status == "failed"
        assert job.progress == 42.0
    finally:
        manager.shutdown()


def test_completed_job_and_result_survive_manager_restart(tmp_path: Path):
    root = tmp_path / "jobs"
    manager = JobManager(root)
    job_id = "e1e2e3e4e5e6"
    work_dir = root / job_id
    work_dir.mkdir()
    output = work_dir / "result.mp4"
    output.write_bytes(b"finished")
    job = Job(
        id=job_id,
        status="done",
        stage="done",
        progress=100.0,
        output_path=output,
        work_dir=work_dir,
        submission_key="completed-submission",
    )
    manager._jobs[job_id] = job
    manager._persist_job(job)
    manager.shutdown()

    restored = JobManager(root)
    try:
        recovered = restored.get(job_id)
        assert recovered is not None
        assert recovered.status == "done"
        assert recovered.output_path == output
        assert recovered.output_path.is_file()
        assert restored.get_by_submission_key("completed-submission") is recovered
    finally:
        restored.shutdown()



def test_personal_kill_windows_are_not_merged_when_they_overlap(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from kingclip.config import ClipConfig
    from kingclip.kill_counter import KillCounterScan, KillMoment, KillRect

    source = tmp_path / "gameplay.mp4"
    source.write_bytes(b"placeholder")
    meta = SimpleNamespace(duration_sec=60.0)
    scan = KillCounterScan(
        rect=KillRect(0.75, 0.12, 0.02, 0.04),
        moments=[KillMoment(10.0, 1), KillMoment(12.0, 2)],
        frames=240,
        reads=240,
        ocr_calls=240,
    )
    monkeypatch.setattr("kingclip.video.probe.probe", lambda _path: meta)
    monkeypatch.setattr("kingclip.kill_counter.scan_kill_counter", lambda _meta: scan)

    manager = JobManager(tmp_path / "jobs")
    try:
        job = Job(
            id="c1c2c3c4c5c6",
            anchor="kills",
            kill_pre=3.0,
            kill_post=3.0,
            work_dir=tmp_path / "jobs" / "c1c2c3c4c5c6",
        )
        plans, returned_meta = manager._plans_for(
            job, source, SimpleNamespace(clip=ClipConfig()), tmp_path / "work"
        )
        assert returned_meta is meta
        assert len(plans) == 2
        assert [(round(plan.start, 2), round(plan.end, 2)) for plan in plans] == [
            (7.0, 13.0),
            (9.0, 15.0),
        ]
    finally:
        manager.shutdown()
