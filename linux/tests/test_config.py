from pukeygoddess_pet.config import Settings, get_drink_tier


def test_defaults_and_clamp():
    s = Settings()
    s.PetHeightPx = 999
    s.CrawlSpeedPxPerSec = 1
    s.ThirstyMinMinutes = 20
    s.ThirstyMaxMinutes = 1
    s.clamp()
    assert s.PetHeightPx == 260
    assert s.CrawlSpeedPxPerSec == 20
    assert s.ThirstyMaxMinutes >= s.ThirstyMinMinutes


def test_drink_tiers():
    assert Settings.get_drink_tier(1) == 1
    assert Settings.get_drink_tier(3) == 1
    assert Settings.get_drink_tier(4) == 2
    assert Settings.get_drink_tier(6) == 2
    assert Settings.get_drink_tier(7) == 3
    assert get_drink_tier(99) == 3


def test_save_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    s = Settings()
    s.PetHeightPx = 100
    s.MusicDanceEnabled = False
    s.save()
    loaded = Settings.load()
    assert loaded.PetHeightPx == 100
    assert loaded.MusicDanceEnabled is False


def test_drink_date_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    s = Settings()
    s.TodayDrinkCount = 5
    s.LastDrinkDate = "1999-01-01"
    s.ensure_drink_date_current()
    assert s.TodayDrinkCount == 0
    assert s.LastDrinkDate != "1999-01-01"
