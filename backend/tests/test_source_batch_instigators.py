"""Forest #73, Transport #508, Weather #448이 새로 만드는 일정만 받는지 본다.

이름은 각 앱의 정의에서 옮겼다. 한쪽만 바꾸면 배포가 컨테이너를 바꾼 뒤에 멈춘다.
"""

from __future__ import annotations

import pytest
from test_forest_added_instigators import AFTER as FOREST_NOW
from test_forest_added_instigators import check
from test_transport_mobility_catalog import AMENITY, KRIC, NAMES

from kor_travel_docker_manager.services import core_candidate_profile as profiles
from kor_travel_docker_manager.services import service_release_core_candidate as core
from kor_travel_docker_manager.services import service_release_weather_candidate as weather
from kor_travel_docker_manager.services.service_release import ServiceReleaseError

FOREST = (
    "arboretum_detail_collection_job_schedule", "barrier_free_trail_collection_job_schedule",
    "camp_shelter_collection_job_schedule", "dulle_section_collection_job_schedule",
    "ecotour_place_collection_job_schedule", "garden_collection_job_schedule",
    "healing_forest_collection_job_schedule", "kid_forest_collection_job_schedule",
    "mountain_info_collection_job_schedule", "mountain_peak_collection_job_schedule",
    "park_overview_collection_job_schedule", "recreation_detail_collection_job_schedule",
    "renowned_forest_collection_job_schedule", "reservation_unit_collection_job_schedule",
    "scenic_resource_collection_job_schedule", "top_mountain_collection_job_schedule",
    "trail_control_collection_job_schedule", "trail_facility_collection_job_schedule",
    "trail_grade_collection_job_schedule", "trail_section_collection_job_schedule",
    "viewpoint_collection_job_schedule", "visit_course_collection_job_schedule",
    "visitor_office_collection_job_schedule",
)
TRANSPORT = (
    "mobility_airport_bus_collection_job_schedule", "mobility_ferry_booking_collection_job_schedule",
    "mobility_ferry_facility_collection_job_schedule", "mobility_ferry_license_collection_job_schedule",
    "mobility_ferry_monthly_collection_job_schedule", "mobility_ferry_stops_collection_job_schedule",
    "mobility_park_parking_collection_job_schedule", "mobility_parking_spaces_collection_job_schedule",
    "mobility_small_ferry_collection_job_schedule",
)
WEATHER = ("twice_daily_krforest_wildfire",)
#: 앱의 위치, 이미 운영에 있는 일정과 센서, 새 이름. 앞선 묶음이 이미 있어도 새 묶음을 받아야 한다.
CASES = [
    pytest.param(profiles.FOREST.location, dict.fromkeys(FOREST_NOW, "STOPPED"), FOREST, id="forest"),
    pytest.param(core.LOCATION, {("schedule", name): "STOPPED" for name in (*NAMES, KRIC, AMENITY)}, TRANSPORT, id="transport"),
    pytest.param(weather.LOCATION, {("schedule", "collect"): "STOPPED"}, WEATHER, id="weather"),
]


def stopped(names):
    return {("schedule", name): "STOPPED" for name in names}


def test_the_groups_hold_exactly_these_names():
    assert (len(FOREST), len(TRANSPORT)) == (23, 9)
    assert core._added_groups(profiles.FOREST.location)[-1] == stopped(FOREST)
    assert core._added_groups(core.LOCATION)[-1] == stopped(TRANSPORT)
    assert core._added_groups(weather.LOCATION) == [stopped(WEATHER)]


@pytest.mark.parametrize(("location", "before", "names"), CASES)
def test_the_new_schedules_arrive_together_and_stopped(monkeypatch, location, before, names):
    after = {**before, **stopped(names)}
    assert check(monkeypatch, before, after, location=location) == set(names)
    # 이 일정이 없는 release와, 이미 있는 다음 release도 그대로 받는다.
    assert check(monkeypatch, before, before, location=location) == frozenset()
    assert check(monkeypatch, after, after, location=location) == frozenset()


@pytest.mark.parametrize(("location", "before", "names"), CASES)
def test_anything_else_is_refused(monkeypatch, location, before, names):
    after, first = {**before, **stopped(names)}, ("schedule", names[0])
    refused = [
        (before, {**after, first: "RUNNING"}, {}),
        (before, {**after, ("schedule", "extra_schedule"): "STOPPED"}, {}),
        (before, {**{key: value for key, value in after.items() if key != first}, ("sensor", names[0]): "STOPPED"}, {}),
        (before, after, {"post": False}),
        (after, before, {}),
    ]
    if len(names) > 1:
        refused.append((before, {key: value for key, value in after.items() if key != first}, {}))
    for old, new, options in refused:
        with pytest.raises(ServiceReleaseError, match="instigator"):
            check(monkeypatch, old, new, location=location, **options)
    for other in {profiles.FOREST.location, core.LOCATION, weather.LOCATION} - {location}:
        with pytest.raises(ServiceReleaseError, match="instigator"):
            check(monkeypatch, before, after, location=other)
