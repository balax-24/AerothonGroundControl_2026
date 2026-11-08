from backend.app.services.qr import QrService


def test_qr_service_extracts_coordinates() -> None:
    service = QrService()

    result = service.parse("TARGET=13.08755,80.27670")

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_rejects_invalid_coordinates() -> None:
    service = QrService()

    result = service.parse("TARGET=113.08755,280.27670")

    assert result.parsed_lat is None
    assert result.parsed_lon is None


def test_qr_service_supports_labeled_coordinates() -> None:
    service = QrService()

    result = service.parse("LAT: 13.08755 LON: 80.27670")

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_supports_plain_coordinate_pair() -> None:
    service = QrService()

    result = service.parse("13.08755 80.27670")

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_supports_geo_uri() -> None:
    service = QrService()

    result = service.parse("geo:13.08755,80.27670")

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_supports_json_payload() -> None:
    service = QrService()

    result = service.parse('{"lat": 13.08755, "lon": 80.27670, "name": "target-a"}')

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_supports_nested_json_payload() -> None:
    service = QrService()

    result = service.parse('{"target": {"latitude": 13.08755, "longitude": 80.27670}}')

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767


def test_qr_service_supports_map_query_format() -> None:
    service = QrService()

    result = service.parse("https://maps.google.com/?q=13.08755,80.27670")

    assert result.parsed_lat == 13.08755
    assert result.parsed_lon == 80.2767
