from datetime import date

from ttc_delay_pipeline.extract.subway import load_manifest, run, run_folder

DAY1 = date(2026, 12, 1)
DAY2 = date(2026, 12, 2)
SINCE_2025 = "TTC Subway Delay Data since 2025.csv"


def _since_2025(package):
    return next(r for r in package["result"]["resources"] if r["name"] == SINCE_2025)


def test_first_run_downloads_all_files_into_dated_folder(tmp_path, make_fake_session):
    summary = run(tmp_path, make_fake_session(), run_date=DAY1)

    assert len(summary.downloaded) == 10
    folder = run_folder(tmp_path, DAY1)
    assert folder == tmp_path / "raw" / "subway" / "2026-12-01"
    assert len(list(folder.iterdir())) == 10
    assert not list(folder.glob("*.part"))  # no half-written files left behind
    assert len(load_manifest(tmp_path)["resources"]) == 10


def test_second_run_with_no_changes_downloads_nothing(tmp_path, make_fake_session):
    run(tmp_path, make_fake_session(), run_date=DAY1)

    session = make_fake_session()
    summary = run(tmp_path, session, run_date=DAY2)

    assert summary.downloaded == []
    assert len(summary.skipped) == 10
    assert session.downloaded == []  # not even a request for a file
    assert not run_folder(tmp_path, DAY2).exists()  # no empty dated folder


def test_changed_file_is_downloaded_and_old_copy_kept(
    tmp_path, make_fake_session, package_response
):
    run(tmp_path, make_fake_session(), run_date=DAY1)

    # The City refreshes the since-2025 file with new rows.
    _since_2025(package_response)["last_modified"] = "2026-11-26T12:00:00"
    session = make_fake_session(package_response, content=b"v2")
    summary = run(tmp_path, session, run_date=DAY2)

    assert summary.downloaded == [SINCE_2025]
    new_file = run_folder(tmp_path, DAY2) / "ttc-subway-delay-data-since-2025.csv"
    old_file = run_folder(tmp_path, DAY1) / "ttc-subway-delay-data-since-2025.csv"
    assert new_file.read_bytes().startswith(b"v2")
    assert old_file.read_bytes().startswith(b"v1")  # raw history is never overwritten

    entry = load_manifest(tmp_path)["resources"][_since_2025(package_response)["id"]]
    assert entry["path"] == "raw/subway/2026-12-02/ttc-subway-delay-data-since-2025.csv"


def test_new_date_but_same_content_is_discarded(tmp_path, make_fake_session, package_response):
    run(tmp_path, make_fake_session(), run_date=DAY1)

    _since_2025(package_response)["last_modified"] = "2026-11-26T12:00:00"
    summary = run(tmp_path, make_fake_session(package_response, content=b"v1"), run_date=DAY2)

    assert summary.downloaded == []
    assert summary.unchanged_content == [SINCE_2025]
    assert not run_folder(tmp_path, DAY2).exists()
    entry = load_manifest(tmp_path)["resources"][_since_2025(package_response)["id"]]
    assert entry["last_modified"] == "2026-11-26T12:00:00"  # date recorded, so next run skips


def test_force_downloads_everything_again(tmp_path, make_fake_session):
    run(tmp_path, make_fake_session(), run_date=DAY1)
    summary = run(tmp_path, make_fake_session(content=b"v2"), run_date=DAY2, force=True)

    assert len(summary.downloaded) == 10
