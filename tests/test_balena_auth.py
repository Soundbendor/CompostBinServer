import httpx

from src.services.balena_auth import verify_balena_device


def _mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_verify_balena_device_accepts_matching_uuid():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["raw_path"] = request.url.raw_path
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(
            200,
            json={
                "d": [
                    {
                        "id": 42,
                        "uuid": "0123456789abcdef0123456789abcdef",
                        "device_name": "fixture-bin-01",
                    }
                ]
            },
        )

    with _mock_client(handler) as client:
        result = verify_balena_device(
            "0123456789abcdef0123456789abcdef",
            "fixture-balena-token",
            api_url="api.example.invalid",
            client=client,
        )

    assert result.status == "verified"
    assert result.device_name == "fixture-bin-01"
    assert seen["auth"] == "Bearer fixture-balena-token"
    assert seen["url"].startswith("https://api.example.invalid/v6/device?")
    assert (
        seen["raw_path"]
        == b"/v6/device?$filter=uuid%20eq%20%270123456789abcdef0123456789abcdef%27&$select=id,uuid,device_name"
    )
    assert b"%24filter" not in seen["raw_path"]
    assert b"%24select" not in seen["raw_path"]


def test_verify_balena_device_rejects_empty_device_list():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"d": []})

    with _mock_client(handler) as client:
        result = verify_balena_device(
            "0123456789abcdef0123456789abcdef",
            "fixture-balena-token",
            api_url="https://api.example.invalid",
            client=client,
        )

    assert result.status == "unauthorized"


def test_verify_balena_device_rejects_mismatched_uuid():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"d": [{"id": 99, "uuid": "fedcba9876543210fedcba9876543210"}]},
        )

    with _mock_client(handler) as client:
        result = verify_balena_device(
            "0123456789abcdef0123456789abcdef",
            "fixture-balena-token",
            api_url="https://api.example.invalid",
            client=client,
        )

    assert result.status == "unauthorized"


def test_verify_balena_device_handles_401_and_403():
    for status_code in (401, 403):
        with _mock_client(lambda req, code=status_code: httpx.Response(code)) as client:
            result = verify_balena_device(
                "0123456789abcdef0123456789abcdef",
                "fixture-bad-token",
                api_url="https://api.example.invalid",
                client=client,
            )
        assert result.status == "unauthorized"


def test_verify_balena_device_handles_upstream_5xx_and_transport_errors():
    with _mock_client(lambda req: httpx.Response(502)) as client:
        result = verify_balena_device(
            "0123456789abcdef0123456789abcdef",
            "fixture-balena-token",
            api_url="https://api.example.invalid",
            client=client,
        )
    assert result.status == "upstream_error"

    def raise_connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    with _mock_client(raise_connect_error) as client:
        result = verify_balena_device(
            "0123456789abcdef0123456789abcdef",
            "fixture-balena-token",
            api_url="https://api.example.invalid",
            client=client,
        )
    assert result.status == "upstream_error"


def test_verify_balena_device_rejects_blank_token():
    result = verify_balena_device(
        "0123456789abcdef0123456789abcdef",
        "   ",
        api_url="https://api.example.invalid",
    )
    assert result.status == "unauthorized"
