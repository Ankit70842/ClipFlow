"""Brief offline checks only; no dependency installation, model loading or video generation."""
import importlib.util,json
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('wan_job',ROOT/'scripts/wan_background.py');wan=importlib.util.module_from_spec(spec);spec.loader.exec_module(wan)
def test_transfer_meter_is_durable_and_stops_at_approved_limit(tmp_path,monkeypatch):
    monkeypatch.setattr(wan,'AREA',tmp_path);meter=wan.Meter();meter.add(1000)
    assert wan.Meter().used>=meter.used
    with pytest.raises(RuntimeError,match='25 GB'):meter.add(wan.CAP)
    assert meter.used<wan.CAP
def test_completed_scene_is_reused_and_changed_output_is_never_regenerated(tmp_path):
    job=wan.Job.__new__(wan.Job);job.folder=tmp_path;job.data={};job.save=lambda stage,**kw:job.data.update(stage=stage,**kw)
    video=tmp_path/'cached.mp4';video.write_bytes(b'cached existing artifact fixture')
    wan.atomic(tmp_path/'validation.json',{'video':str(video),'sha256':wan.sha(video)})
    job.sample(None,None);assert job.data['state']=='completed'
    video.write_bytes(b'changed')
    with pytest.raises(RuntimeError,match='refusing automatic regeneration'):job.sample(None,None)
