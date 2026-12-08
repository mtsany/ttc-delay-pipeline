from ttc_delay_pipeline.extract.ckan import filename_from_url, select_data_resources


def test_selects_only_the_delay_data_files(package_response):
    resources = package_response["result"]["resources"]
    names = {r["name"] for r in select_data_resources(resources)}

    # 9 yearly/partial-year Excel files + the since-2025 CSV
    assert len(names) == 10
    assert "TTC Subway Delay Data since 2025.csv" in names
    assert "ttc-subway-delay-data-2024" in names


def test_skips_docs_other_formats_and_datastore_dumps(package_response):
    resources = package_response["result"]["resources"]
    selected = select_data_resources(resources)
    names = {r["name"] for r in selected}

    assert not any("readme" in n.lower() or "code" in n.lower() for n in names)
    assert {r["format"] for r in selected} <= {"XLSX", "CSV"}
    assert not any("/datastore/dump/" in r["url"] for r in selected)


def test_filename_from_url():
    url = "https://example.ca/dataset/x/resource/y/download/ttc-subway-delay-2024.xlsx"
    assert filename_from_url(url) == "ttc-subway-delay-2024.xlsx"
    assert filename_from_url(url + "?foo=1") == "ttc-subway-delay-2024.xlsx"
