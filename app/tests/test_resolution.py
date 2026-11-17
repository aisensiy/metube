import asyncio
import json
import shutil
import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

import ytdl
from ytdl import Download, DownloadInfo, _download_info_from_record, _download_info_to_record, _probe_video_resolution

# CI runners ship neither ffmpeg nor ffprobe, so the real-binary tests below
# skip there; the hermetic monkeypatched tests still cover the probe in CI.
requires_ffmpeg = pytest.mark.skipif(
    shutil.which('ffmpeg') is None or shutil.which('ffprobe') is None,
    reason='ffmpeg/ffprobe is not installed',
)


@requires_ffmpeg
def test_probe_reports_actual_video_dimensions(tmp_path):
    video = tmp_path / 'video.mkv'
    subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=size=320x240:rate=1',
        '-frames:v', '1', '-c:v', 'ffv1', str(video),
    ], check=True)
    assert _probe_video_resolution(str(video)) == (320, 240)


@requires_ffmpeg
def test_completed_download_persists_actual_resolution(tmp_path):
    video = tmp_path / 'video.mkv'
    subprocess.run([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=size=320x240:rate=1',
        '-frames:v', '1', '-c:v', 'ffv1', str(video),
    ], check=True)
    info = DownloadInfo('id', 'title', 'https://example.com', 'best', 'video', 'auto',
                        'any', '', '', None, None, 0, False, '')
    download = Download(str(tmp_path), str(tmp_path), '%(title)s.%(ext)s',
                        '%(title)s.%(ext)s', 'best', 'any', {}, info)
    statuses = []
    status_queue = MagicMock()
    status_queue.put.side_effect = statuses.append
    download.status_queue = status_queue
    download._make_postprocessor_hook()({
        'postprocessor': 'MoveFiles', 'status': 'finished',
        'info_dict': {'filepath': str(video)},
    })
    status_queue.get.side_effect = [*statuses, None]
    download.notifier = AsyncMock()

    async def update():
        download.loop = asyncio.get_running_loop()
        await download.update_status()

    asyncio.run(update())
    restored = _download_info_from_record(_download_info_to_record(info, include_entry=False))
    assert (restored.video_width, restored.video_height) == (320, 240)
    assert restored.to_public_dict()['quality'] == 'best'


def test_probe_parses_ffprobe_json(monkeypatch):
    result = MagicMock(stdout=json.dumps({'streams': [{'width': 3840, 'height': 2160}]}))
    monkeypatch.setattr(ytdl.subprocess, 'run', lambda *args, **kwargs: result)
    assert _probe_video_resolution('video.mkv') == (3840, 2160)


def test_probe_treats_malformed_ffprobe_output_as_unknown(monkeypatch):
    for stdout in (
        'not json',
        json.dumps({'streams': []}),
        json.dumps({'streams': [{'width': 'N/A', 'height': 'N/A'}]}),
    ):
        result = MagicMock(stdout=stdout)
        monkeypatch.setattr(ytdl.subprocess, 'run', lambda *args, **kwargs: result)
        assert _probe_video_resolution('video.mkv') is None


def test_probe_failure_is_not_a_download_failure(tmp_path):
    assert _probe_video_resolution(str(tmp_path / 'missing.mp4')) is None
