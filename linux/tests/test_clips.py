from pukeygoddess_pet.clips import ClipLibrary, MUSIC_CLIP_IDS


def test_clip_library_loads_metadata_and_frames():
    lib = ClipLibrary()
    assert lib.has_clip("startup")
    assert lib.has_clip("thirsty")
    for cid in MUSIC_CLIP_IDS:
        assert lib.has_clip(cid)
    clip = lib.get_clip("startup", 0.0)
    assert clip is not None
    assert len(clip.frames) == clip.meta.frame_count
    f = clip.frames[0]
    assert not f.isNull()
    assert f.width() == clip.meta.frame_width
    assert clip.get_frame_duration_sec(0) > 0
    assert 0 <= clip.sample_frame_at_beat(0.0) < len(clip.frames)


def test_crawl_frames_present():
    lib = ClipLibrary()
    frames = lib.get_crawl_frames()
    assert len(frames) == 3
    assert frames[0].width() == 496 and frames[0].height() == 374


def test_evict_idle():
    lib = ClipLibrary()
    lib.get_clip("startup", now_sec=0.0)
    assert "startup" in lib._cache
    lib.evict_idle_clips(100.0, 15.0, None)
    assert "startup" not in lib._cache
