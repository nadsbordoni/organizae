from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

with patch.dict(
    "os.environ",
    {
        "DB_HOST": "localhost",
        "DB_NAME": "organizae_test",
        "DB_USER": "test",
        "DB_PASSWORD": "test",
    },
):
    from app.main import app
    from app.modules.businesses.router import get_business_service

from app.modules.auth.dependencies import get_current_user
from app.modules.businesses.exceptions import (
    BusinessNotFoundError,
    InvalidLogoError,
    LogoTooLargeError,
)
from app.modules.businesses.logo import LOGO_SIDE, MAX_LOGO_BYTES, prepare_logo
from app.modules.businesses.models import Business, ServiceMode
from app.modules.businesses.repository import BusinessRepository
from app.modules.businesses.service import BusinessService
from app.modules.users.models import User

business_id = UUID("8ccacb20-1d36-44a7-9d32-08ac5f6bf15e")


def image_bytes(image_format: str, size: tuple[int, int] = (1024, 600)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, (200, 120, 160)).save(output, format=image_format)
    return output.getvalue()


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_logo_is_reencoded_as_small_webp(image_format: str) -> None:
    logo = prepare_logo(image_bytes(image_format))

    with Image.open(BytesIO(logo)) as image:
        assert image.format == "WEBP"
        assert max(image.size) == LOGO_SIDE
        assert image.size == (LOGO_SIDE, 300)


@pytest.mark.parametrize(
    "data",
    [
        b"not an image",
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        image_bytes("GIF", (10, 10)),
        image_bytes("PNG")[:200],
    ],
)
def test_invalid_logo_is_refused(data: bytes) -> None:
    with pytest.raises(InvalidLogoError):
        prepare_logo(data)


def test_logo_over_5_mb_is_refused_before_reading() -> None:
    with pytest.raises(LogoTooLargeError):
        prepare_logo(b"0" * (MAX_LOGO_BYTES + 1))


@pytest.fixture
def service() -> BusinessService:
    service = BusinessService(Mock(spec=Session))
    service.repository = Mock(spec=BusinessRepository)
    service.repository.get_by_id.return_value = Business(
        id=business_id,
        name="Studio",
        category_id=1,
        whatsapp="81999999999",
        service_mode=ServiceMode.PRESENCIAL,
    )
    service.repository.set_logo.side_effect = lambda business, *_args, **_kw: business
    return service


def test_set_logo_stores_the_prepared_image_and_commits(
    service: BusinessService,
) -> None:
    service.set_logo(business_id, image_bytes("PNG"))

    business, logo = service.repository.set_logo.call_args.args
    assert business.id == business_id
    assert Image.open(BytesIO(logo)).format == "WEBP"
    assert service.repository.set_logo.call_args.kwargs["updated_at"].tzinfo is UTC
    service.session.commit.assert_called_once_with()


def test_invalid_logo_never_reaches_the_database(service: BusinessService) -> None:
    with pytest.raises(InvalidLogoError):
        service.set_logo(business_id, b"not an image")
    service.repository.set_logo.assert_not_called()
    service.session.commit.assert_not_called()


def test_remove_logo_clears_both_columns(service: BusinessService) -> None:
    service.remove_logo(business_id)

    _business, logo = service.repository.set_logo.call_args.args
    assert logo is None
    assert service.repository.set_logo.call_args.kwargs == {"updated_at": None}
    service.session.commit.assert_called_once_with()


def test_missing_logo_is_not_found(service: BusinessService) -> None:
    with pytest.raises(BusinessNotFoundError):
        service.get_logo(business_id)


@pytest.fixture
def client() -> Iterator[tuple[TestClient, Mock]]:
    service = Mock(spec=BusinessService)
    app.dependency_overrides[get_business_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(), business_id=business_id, is_active=True
    )
    try:
        with TestClient(app) as test_client:
            yield test_client, service
    finally:
        app.dependency_overrides.pop(get_business_service)
        app.dependency_overrides.pop(get_current_user, None)


def test_upload_route_sends_the_file_to_the_service(
    client: tuple[TestClient, Mock],
) -> None:
    test_client, service = client
    service.set_logo.return_value = Business(
        id=business_id,
        name="Studio",
        category_id=1,
        whatsapp="81999999999",
        service_mode=ServiceMode.PRESENCIAL,
        logo_updated_at=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )
    data = image_bytes("PNG")

    response = test_client.put(
        f"/api/v1/businesses/{business_id}/logo",
        files={"file": ("logo.png", data, "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["logo_updated_at"] == "2026-11-30T12:00:00Z"
    service.set_logo.assert_called_once_with(business_id, data)


def test_upload_errors_map_to_http(client: tuple[TestClient, Mock]) -> None:
    test_client, service = client
    path = f"/api/v1/businesses/{business_id}/logo"
    files = {"file": ("logo.png", b"x", "image/png")}

    service.set_logo.side_effect = LogoTooLargeError("Logo must have at most 5 MB")
    assert test_client.put(path, files=files).status_code == 413
    service.set_logo.side_effect = InvalidLogoError("not an image")
    assert test_client.put(path, files=files).status_code == 422
    assert (
        test_client.put(f"/api/v1/businesses/{uuid4()}/logo", files=files).status_code
        == 404
    )


def test_upload_and_delete_need_the_owner(client: tuple[TestClient, Mock]) -> None:
    test_client, service = client
    app.dependency_overrides.pop(get_current_user)
    path = f"/api/v1/businesses/{business_id}/logo"

    assert test_client.put(path, files={"file": ("a.png", b"x")}).status_code == 401
    assert test_client.delete(path).status_code == 401
    service.set_logo.assert_not_called()
    service.remove_logo.assert_not_called()


def test_public_logo_is_served_without_login(client: tuple[TestClient, Mock]) -> None:
    test_client, service = client
    app.dependency_overrides.pop(get_current_user)
    service.get_logo.return_value = b"RIFF....WEBP"

    response = test_client.get(f"/api/v1/public/businesses/{business_id}/logo")

    assert response.status_code == 200
    assert response.content == b"RIFF....WEBP"
    assert response.headers["content-type"] == "image/webp"
    assert "max-age" in response.headers["cache-control"]
    service.get_logo.side_effect = BusinessNotFoundError("Logo not found")
    assert (
        test_client.get(f"/api/v1/public/businesses/{business_id}/logo").status_code
        == 404
    )


def test_migration_adds_logo_columns_together() -> None:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
    )
    scripts = ScriptDirectory.from_config(config)
    revision = scripts.get_revision("2b2ed8fa153f")
    assert revision.down_revision == "0b07952a538e"
    assert revision.revision in {
        item.revision
        for item in scripts.iterate_revisions("head", revision.down_revision)
    }
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        revision.module.upgrade()
    sql = output.getvalue()

    assert "ADD COLUMN logo BYTEA" in sql
    assert "ADD COLUMN logo_updated_at TIMESTAMP WITH TIME ZONE" in sql
    assert "CONSTRAINT ck_businesses_logo_updated_at CHECK" in sql
