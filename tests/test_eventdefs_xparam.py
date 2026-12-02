from vlog.eventdefs import (
    EventDef,
    default_events,
    expand_keyword,
    has_placeholder,
    import_compact,
    keyword_anchors,
)


def test_expand_xparam():
    assert expand_keyword("WARNING[xParam]", "dms") == "WARNING[dms]"
    assert expand_keyword("WARNING[xParam]", "dms").startswith("WARNING[")
    assert expand_keyword("{xParam}", "x") == "{x}"
    assert expand_keyword("[param]", "x") == "[x]"


def test_matches_xparam():
    e = EventDef("safety", "主动安全", ["WARNING[xParam]"], params=["dms", "adas"])
    hit = e.matches_keyword("xx WARNING[dms] yy", "xx warning[dms] yy")
    assert hit == ("WARNING[dms]", "dms")
    assert e.matches_keyword("WARNING[Faceid]", "warning[faceid]") is None


def test_legacy_param_still_works():
    e = EventDef("old", "旧", ["WARNING["], params=["dms"])
    assert e.matches_keyword("WARNING[dms]", "warning[dms]") == ("WARNING[", "dms")


def test_scan_anchors_use_static_fragment():
    assert keyword_anchors("WARNING[xParam]", ["dms", "adas"]) == ["WARNING"]
    assert has_placeholder("WARNING[xParam]")
    assert not has_placeholder("WARNING[")


def test_import_compact_normalizes_to_xparam():
    events = import_compact(
        [{"标题": "主动安全", "关键词": "warning[param]", "param": ["dms"]}]
    )
    assert events[0].keywords == ["warning[xParam]"]
    assert events[0].params == ["dms"]


def test_default_safety_uses_xparam():
    safety = next(e for e in default_events("profile_a") if e.id == "safety")
    assert safety.keywords == ["WARNING[xParam]"]
    assert safety.validate() is None


def test_validation():
    e = EventDef("x", "x", ["WARNING[xParam]"], params=[])
    assert "参数" in e.validate()
    e2 = EventDef("x", "x", mode="run_end", start_keywords=[])
    assert "启动锚点" in e2.validate()
    e3 = EventDef("x", "x", mode="ping_gap", keywords=["64 bytes"], kind="drop", gap_seconds=0)
    assert "阈值" in e3.validate()
