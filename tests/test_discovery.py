"""Tests for reading and sorting the SHAC object list.

The page below is invented. It copies the structure of a real SHAC touch
page but none of its content.
"""
import json

import pytest

from homeassistant_clipsal_cbus.discovery import (
    DiscoveryError,
    build_draft,
    clean_name,
    decode_address,
    parse_touch_page,
    zones_for_form,
)
from homeassistant_clipsal_cbus.layout import normalise_ac_zones


def _addr(app, group, net=0):
    if app == 250:
        return (250 << 24) | group
    return (app << 24) | (net << 16) | (group << 8)


def _tag(app, group, name, net=0):
    return {"app": app, "id": app * 1000 + group, "net": net, "tag": name, "tagid": group, "tagtype": "G"}


GROUPS = [
    (1, 5, "Hall Shutter 1", "shutters"),
    (56, 1, "Group 1 - Lounge DL", None),
    (56, 2, "Group 2 - Porch LIGHTS", None),
    (56, 3, "Group 3 - Laundry FAN", None),
    (56, 4, "Group 4 - N/A", None),
    (56, 5, "Group 5 - Hall PIR", None),
    (56, 6, "Group 6 - Study Curtain", None),
    (56, 7, "Group 7 - Bed blind", None),
    (56, 8, "Group 8 - Occupancy", None),
    (202, 0, "Test Scene", None),
    (202, 1, "Trigger Group 1", None),
    (202, 2, "Trigger Group 2 - Party", None),
    (48, 0, "coolmaster_1_Power", None),
    (48, 1, "coolmaster_1_Temperature", None),
    (48, 2, "coolmaster_1_Fan", None),
    (48, 3, "coolmaster_1_Mode", None),
    (48, 16, "coolmaster_1_TempUP", None),
    (48, 17, "coolmaster_1_TempDOWN", None),
    (48, 4, "coolmaster_2_Power", None),
    (48, 6, "coolmaster_2_Fan", None),
    (250, 2, "Aircon_1_CurrentTemp", None),
    (250, 13, "Aircon_1_SetTemp", None),
    (250, 10, "Aircon_1_Power", None),
    (250, 255, "Time", None),
]


def make_page(groups=GROUPS, extra_objects=()):
    data = {
        "widgets": {"1": {"name": 'A "quoted" } brace and objects = {', "items": []}},
        "levels": {"3": {"name": "Somewhere"}},
        "cbustags": [{"id": 1, "tag": "Site", "tagid": 0, "tagtype": "N"}]
        + [{"id": 2, "net": 0, "tag": "Lighting", "tagid": 56, "tagtype": "A"}]
        + [_tag(app, group, name) for app, group, name, _ in groups],
    }
    objects = []
    for app, group, _name, control in groups:
        obj = {"id": _addr(app, group), "datatype": 5, "datadec": {"level": 0, "target": 0}}
        if control:
            obj["visparams"] = json.dumps({"control": control})
        objects.append(obj)
    objects.append({"id": _addr(56, 9), "datatype": 5, "datadec": {"level": 255}})
    objects.append({"id": _addr(250, 99), "datatype": 12, "datadec": 21, "name": "0/250/99"})
    objects.extend(extra_objects)
    return (
        "<html><script>\nvar Globals = {config: {}};\n</script><script>\n$(function() {\n"
        f"var data = {json.dumps(data)}, objects = {json.dumps({'data': objects})};\n"
        "});\n</script></html>"
    )


def test_decode_address_matches_the_integration_encoding():
    assert decode_address(939524352) == (56, 0, 1)
    assert decode_address(4194304013) == (250, 0, 13)
    assert decode_address(_addr(48, 17)) == (48, 0, 17)


def test_parse_reads_names_levels_and_controls():
    objects = parse_touch_page(make_page())
    by_key = {(o.app, o.group): o for o in objects}
    assert by_key[(56, 1)].name == "Group 1 - Lounge DL"
    assert by_key[(56, 9)].name is None
    assert by_key[(56, 9)].level == 255
    assert by_key[(250, 99)].name is None  # an address is not a name
    assert by_key[(250, 99)].level == 21
    assert by_key[(1, 5)].control == "shutters"


def test_parse_rejects_pages_without_objects():
    with pytest.raises(DiscoveryError):
        parse_touch_page("<html>login required</html>")
    with pytest.raises(DiscoveryError):
        parse_touch_page('var data = {"cbustags": []}, objects = {"data": []};')


def test_lighting_groups_are_sorted_by_name():
    draft = build_draft(parse_touch_page(make_page()))
    groups = {kind: {c.group for c in items} for kind, items in draft.candidates.items()}
    assert groups["lights"] == {1, 2, 4, 9}
    assert groups["fans"] == {3}
    assert groups["blinds"] == {6, 7}
    assert groups["motion_sensors"] == {5, 8}


def test_placeholders_start_unticked_and_names_are_cleaned():
    draft = build_draft(parse_touch_page(make_page()))
    lights = {c.group: c for c in draft.candidates["lights"]}
    assert lights[1].selected and lights[1].name == "Lounge DL"
    assert not lights[4].selected  # "N/A"
    assert not lights[9].selected and lights[9].name == "Group 9"  # no name on the SHAC
    scenes = {c.group: c for c in draft.candidates["scenes"]}
    assert not scenes[0].selected  # "Test Scene"
    assert not scenes[1].selected  # generic "Trigger Group 1"
    assert scenes[2].selected and scenes[2].name == "Party"


def test_visualisation_and_other_objects_are_ignored():
    draft = build_draft(parse_touch_page(make_page()))
    found = {c.group for items in draft.candidates.values() for c in items}
    assert 5 in found  # the lighting PIR, not the app 1 shutter
    assert draft.ignored >= 4  # app 1 shutter, Aircon_1_Power, Time, 0/250/99


def test_ac_zones_are_pieced_together_by_unit_number():
    draft = build_draft(parse_touch_page(make_page()))
    complete = draft.complete_zones
    assert [z.unit for z in complete] == [1]
    assert complete[0].to_form() == {
        "name": "AC Zone 1",
        "power": 0,
        "mode": 3,
        "fan": 2,
        "temp_up": 16,
        "temp_down": 17,
        "current_temp_group": 2,
        "set_temp_group": 13,
    }
    incomplete = draft.incomplete_zones
    assert [z.unit for z in incomplete] == [2]
    assert "mode" in incomplete[0].missing
    # What is pre-filled must pass the same validation as the manual screen.
    assert normalise_ac_zones(zones_for_form(draft))[0]["name"] == "AC Zone 1"


def test_saved_layout_wins_over_guesses():
    existing = {
        "lights": {"3": "Laundry Exhaust"},  # the SHAC calls it a fan
        "motion_sensors": {"8": "Upstairs Occupancy"},
        "ac_zones": [
            {"name": "Main", "power": 0, "mode": 3, "fan": 2, "temp_up": 6,
             "temp_down": 17, "current_temp_group": 2, "set_temp_group": 13}
        ],
    }
    draft = build_draft(parse_touch_page(make_page()), existing=existing)
    lights = {c.group: c for c in draft.candidates["lights"]}
    assert lights[3].name == "Laundry Exhaust" and lights[3].selected
    assert 3 not in {c.group for c in draft.candidates["fans"]}
    motion = {c.group: c for c in draft.candidates["motion_sensors"]}
    assert motion[8].name == "Upstairs Occupancy"
    zones = zones_for_form(draft, existing)
    assert [z["name"] for z in zones] == ["Main"] and zones[0]["temp_up"] == 6


def test_other_networks_are_ignored():
    page = make_page(extra_objects=[{"id": _addr(56, 30, net=1), "datadec": {"level": 0}}])
    draft = build_draft(parse_touch_page(page))
    assert 30 not in {c.group for c in draft.candidates["lights"]}


@pytest.mark.parametrize(
    ("shac", "group", "expected"),
    [
        ("Group 12 - Powder FAN", 12, "Powder FAN"),
        ("Trigger Group 3 - Movie", 3, "Movie"),
        ("coolmaster_1_Mode", 3, "coolmaster_1_Mode"),
        (None, 7, "Group 7"),
        ("Group 4 -", 4, "Group 4 -"),
    ],
)
def test_clean_name(shac, group, expected):
    assert clean_name(shac, group) == expected


def test_labels_show_the_shac_name_once():
    draft = build_draft(parse_touch_page(make_page()))
    lights = {c.group: c for c in draft.candidates["lights"]}
    assert lights[1].label == "Group 1 - Lounge DL"
    assert lights[9].label == "Group 9 · no name on the SHAC"
    scenes = {c.group: c for c in draft.candidates["scenes"]}
    assert scenes[0].label == "Group 0 · Test Scene"
    assert scenes[2].label == "Trigger Group 2 - Party"
    labels = [c.label for items in draft.candidates.values() for c in items]
    assert len(labels) == len(set(labels))


def test_saved_groups_missing_from_the_shac_are_kept():
    draft = build_draft(parse_touch_page(make_page()), existing={"lights": {"99": "Old Light"}})
    old = {c.group: c for c in draft.candidates["lights"]}[99]
    assert old.selected and old.name == "Old Light" and not old.on_shac
    assert "not in the SHAC" in old.label
