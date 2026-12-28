import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.db import database


class EntrySchemaRepairTests(TestCase):
    @patch("app.db.database.text", side_effect=lambda statement: statement)
    @patch("app.db.database.inspect")
    def test_adds_archived_column_when_missing(self, inspect_mock, text_mock):
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries"]
        inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "title"},
            {"name": "speakers"},
            {"name": "additional_context"},
            {"name": "transcript_words"},
            {"name": "transcript_segments"},
            {"name": "user_id"},
            {"name": "project_id"},
        ]
        inspect_mock.return_value = inspector

        connection = MagicMock()
        begin_context = MagicMock()
        begin_context.__enter__.return_value = connection
        begin_context.__exit__.return_value = None

        with patch.object(database.engine, "begin", return_value=begin_context):
            database.ensure_entry_schema()

        statements = [call.args[0] for call in text_mock.call_args_list]
        # Pinned exactly: a stray or duplicated clause must fail this test.
        self.assertEqual(
            statements,
            [
                "ALTER TABLE entries ADD COLUMN archived BOOLEAN NOT NULL DEFAULT false",
                "ALTER TABLE entries ADD COLUMN file_size_bytes BIGINT",
                "ALTER TABLE entries ADD COLUMN duration_seconds DOUBLE PRECISION",
                "ALTER TABLE entries ADD COLUMN word_count INTEGER",
                "ALTER TABLE entries ADD COLUMN callback_url VARCHAR(2048)",
                "ALTER TABLE entries ADD COLUMN callback_secret VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN summary_pending BOOLEAN NOT NULL "
                "DEFAULT false",
                "ALTER TABLE entries ADD COLUMN failed_attempts INTEGER NOT NULL "
                "DEFAULT 0",
                "ALTER TABLE entries ADD COLUMN original_transcript TEXT",
                "ALTER TABLE entries ADD COLUMN original_transcript_words TEXT",
                "ALTER TABLE entries ADD COLUMN original_transcript_segments TEXT",
                "ALTER TABLE entries ADD COLUMN asr_model VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN transcription_provider VARCHAR(50)",
                "ALTER TABLE entries ADD COLUMN transcription_model VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN summary_model VARCHAR(255)",
            ],
        )
        self.assertEqual(connection.execute.call_count, 15)

    @patch("app.db.database.text", side_effect=lambda statement: statement)
    @patch("app.db.database.inspect")
    def test_adds_metadata_columns_when_missing(self, inspect_mock, text_mock):
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries"]
        inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "title"},
            {"name": "archived"},
            {"name": "transcript_words"},
            {"name": "transcript_segments"},
            {"name": "user_id"},
            {"name": "project_id"},
        ]
        inspect_mock.return_value = inspector

        connection = MagicMock()
        begin_context = MagicMock()
        begin_context.__enter__.return_value = connection
        begin_context.__exit__.return_value = None

        with patch.object(database.engine, "begin", return_value=begin_context):
            database.ensure_entry_schema()

        statements = [call.args[0] for call in text_mock.call_args_list]
        # Pinned exactly rather than compared against len(statements), which
        # would be true by construction and could never fail.
        self.assertEqual(
            statements,
            [
                "ALTER TABLE entries ADD COLUMN speakers TEXT",
                "ALTER TABLE entries ADD COLUMN additional_context TEXT",
                "ALTER TABLE entries ADD COLUMN file_size_bytes BIGINT",
                "ALTER TABLE entries ADD COLUMN duration_seconds DOUBLE PRECISION",
                "ALTER TABLE entries ADD COLUMN word_count INTEGER",
                "ALTER TABLE entries ADD COLUMN callback_url VARCHAR(2048)",
                "ALTER TABLE entries ADD COLUMN callback_secret VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN summary_pending BOOLEAN NOT NULL "
                "DEFAULT false",
                "ALTER TABLE entries ADD COLUMN failed_attempts INTEGER NOT NULL "
                "DEFAULT 0",
                "ALTER TABLE entries ADD COLUMN original_transcript TEXT",
                "ALTER TABLE entries ADD COLUMN original_transcript_words TEXT",
                "ALTER TABLE entries ADD COLUMN original_transcript_segments TEXT",
                "ALTER TABLE entries ADD COLUMN asr_model VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN transcription_provider VARCHAR(50)",
                "ALTER TABLE entries ADD COLUMN transcription_model VARCHAR(255)",
                "ALTER TABLE entries ADD COLUMN summary_model VARCHAR(255)",
            ],
        )
        self.assertEqual(connection.execute.call_count, 16)

    @patch("app.db.database.inspect")
    def test_skips_when_all_columns_exist(self, inspect_mock):
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries"]
        inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "archived"},
            {"name": "speakers"},
            {"name": "additional_context"},
            {"name": "transcript_words"},
            {"name": "transcript_segments"},
            {"name": "user_id"},
            {"name": "project_id"},
            {"name": "file_size_bytes"},
            {"name": "duration_seconds"},
            {"name": "word_count"},
            {"name": "callback_url"},
            {"name": "callback_secret"},
            {"name": "summary_pending"},
            {"name": "failed_attempts"},
            {"name": "original_transcript"},
            {"name": "original_transcript_words"},
            {"name": "original_transcript_segments"},
            {"name": "asr_model"},
            {"name": "transcription_provider"},
            {"name": "transcription_model"},
            {"name": "summary_model"},
        ]
        inspect_mock.return_value = inspector

        begin_mock = MagicMock()

        with patch.object(database.engine, "begin", begin_mock):
            database.ensure_entry_schema()

        begin_mock.assert_not_called()

    @patch("app.db.database.text", side_effect=lambda statement: statement)
    @patch("app.db.database.inspect")
    def test_adds_ownership_columns_when_missing(self, inspect_mock, text_mock):
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries"]
        inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "archived"},
            {"name": "speakers"},
            {"name": "additional_context"},
            {"name": "transcript_words"},
            {"name": "transcript_segments"},
        ]
        inspect_mock.return_value = inspector

        connection = MagicMock()
        begin_context = MagicMock()
        begin_context.__enter__.return_value = connection
        begin_context.__exit__.return_value = None

        with patch.object(database.engine, "begin", return_value=begin_context):
            database.ensure_entry_schema()

        statements = [call.args[0] for call in text_mock.call_args_list]
        self.assertIn("ALTER TABLE entries ADD COLUMN user_id UUID", statements)
        self.assertIn("ALTER TABLE entries ADD COLUMN project_id UUID", statements)

    @patch("app.db.database.text", side_effect=lambda statement: statement)
    @patch("app.db.database.inspect")
    def test_adds_metric_columns_when_missing(self, inspect_mock, text_mock):
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries"]
        inspector.get_columns.return_value = [
            {"name": "id"},
            {"name": "archived"},
            {"name": "speakers"},
            {"name": "additional_context"},
            {"name": "transcript_words"},
            {"name": "transcript_segments"},
            {"name": "user_id"},
            {"name": "project_id"},
        ]
        inspect_mock.return_value = inspector

        connection = MagicMock()
        begin_context = MagicMock()
        begin_context.__enter__.return_value = connection
        begin_context.__exit__.return_value = None

        with patch.object(database.engine, "begin", return_value=begin_context):
            database.ensure_entry_schema()

        statements = [call.args[0] for call in text_mock.call_args_list]
        self.assertIn(
            "ALTER TABLE entries ADD COLUMN file_size_bytes BIGINT",
            statements,
        )
        self.assertIn(
            "ALTER TABLE entries ADD COLUMN duration_seconds DOUBLE PRECISION",
            statements,
        )
        self.assertIn(
            "ALTER TABLE entries ADD COLUMN word_count INTEGER",
            statements,
        )

    @patch("app.db.database.text", side_effect=lambda statement: statement)
    @patch("app.db.database.inspect")
    def test_adds_callback_columns_to_upload_links(self, inspect_mock, text_mock):
        complete_entries = [
            {"name": name}
            for name in (
                "id",
                "archived",
                "speakers",
                "additional_context",
                "transcript_words",
                "transcript_segments",
                "user_id",
                "project_id",
                "file_size_bytes",
                "duration_seconds",
                "word_count",
                "callback_url",
                "callback_secret",
                "summary_pending",
                "failed_attempts",
                "original_transcript",
                "original_transcript_words",
                "original_transcript_segments",
                "asr_model",
                "transcription_provider",
                "transcription_model",
                "summary_model",
            )
        ]
        inspector = MagicMock()
        inspector.get_table_names.return_value = ["entries", "upload_sessions"]
        inspector.get_columns.side_effect = lambda table: (
            complete_entries if table == "entries" else [{"name": "id"}]
        )
        inspect_mock.return_value = inspector

        connection = MagicMock()
        begin_context = MagicMock()
        begin_context.__enter__.return_value = connection
        begin_context.__exit__.return_value = None

        with patch.object(database.engine, "begin", return_value=begin_context):
            database.ensure_entry_schema()

        statements = [call.args[0] for call in text_mock.call_args_list]
        self.assertEqual(
            statements,
            [
                "ALTER TABLE upload_sessions ADD COLUMN callback_url VARCHAR(2048)",
                "ALTER TABLE upload_sessions ADD COLUMN callback_secret VARCHAR(255)",
                "ALTER TABLE upload_sessions ADD COLUMN asr_model VARCHAR(255)",
            ],
        )
