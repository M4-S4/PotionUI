"""An SVG carries script that runs on PotionUI's origin, so no upload path stores one."""

from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from src.features.generation.exceptions import UploadFailedException
from src.features.generation.history_facade import GenerationHistoryFacade
from src.features.media.media_types import MediaTypeResolver
from src.features.media.store import MediaStore

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(document.domain)</script></svg>'


@pytest.mark.parametrize("content_type", ["image/svg+xml", "IMAGE/SVG+XML", "image/svg+xml; charset=utf-8", "text/html"])
def test_svg_and_html_content_types_are_not_valid_media(content_type):
    assert not MediaTypeResolver().is_valid_media_type(content_type)


def test_raster_content_types_stay_valid():
    resolver = MediaTypeResolver()
    assert resolver.is_valid_media_type("image/png")
    assert resolver.is_valid_media_type("video/mp4")


def _store():
    store = MediaStore.__new__(MediaStore)
    store.media_types = MediaTypeResolver()
    store.plugins = Mock()
    store.storage_driver = Mock()
    store.upload_repo = Mock()
    store.check_upload_size = Mock()
    return store


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename, content_type",
    [("evil.svg", "image/svg+xml"), ("evil.svg", "image/png"), ("evil.html", "image/png")],
)
async def test_media_upload_refuses_svg_before_writing(filename, content_type):
    store = _store()

    with pytest.raises(ValueError):
        await store.upload_media(SVG, filename, content_type, user_id="attacker")

    store.storage_driver.put_bytes.assert_not_called()


class TestGenerationUploadRefusesSvg:
    def _facade(self, tmp_path):
        self.repo = Mock()
        self.repo.create.return_value = Mock()
        plugins = Mock()
        context = Mock()
        context.data = {"blocked": False}
        plugins.execute_hook.return_value = (context, [])
        file_service = Mock()
        file_service.get_full_path.side_effect = lambda rel: str(tmp_path / rel)
        self.file_service = file_service
        return GenerationHistoryFacade(
            generation_repo=self.repo,
            file_service=file_service,
            plugin_registry=plugins,
            run_report_repository=Mock(),
        )

    @staticmethod
    def _file(filename, content_type):
        upload = MagicMock()
        upload.filename = filename
        upload.content_type = content_type
        upload.size = len(SVG)
        upload.read = AsyncMock(return_value=SVG)
        return upload

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "filename, content_type",
        [("evil.svg", "image/svg+xml"), ("evil.svg", "image/png"), ("evil.htm", "video/mp4")],
    )
    async def test_svg_generation_upload_is_refused(self, tmp_path, filename, content_type):
        facade = self._facade(tmp_path)

        with pytest.raises(UploadFailedException):
            await facade.upload_generations([self._file(filename, content_type)], [], "attacker")

        self.repo.add_file.assert_not_called()
        self.file_service.storage_driver.put_bytes.assert_not_called()
