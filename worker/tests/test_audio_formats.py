import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.services.audio_conversion_service import AudioConversionService

logger.remove()


class InputFormatTests(TestCase):
    def setUp(self):
        with patch("app.services.audio_conversion_service.S3Service"):
            self.service = AudioConversionService()
        self.service.s3_service = MagicMock()
        self.service.s3_service.file_exists.return_value = True
        self.service.s3_service.get_file_info.return_value = {"size": 1024}

    def test_accepts_every_listed_format(self):
        self.assertIn(".opus", self.service.get_supported_input_formats())
        for extension in self.service.get_supported_input_formats():
            with self.subTest(extension=extension):
                self.assertEqual(
                    self.service.validate_input_file(f"uploads/recording{extension}"),
                    (True, None),
                )

    def test_refuses_other_formats(self):
        valid, error = self.service.validate_input_file("uploads/notes.txt")
        self.assertFalse(valid)
        self.assertIn("Unsupported input format", error)
