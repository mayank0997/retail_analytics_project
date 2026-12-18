import io
import unittest
from unittest.mock import MagicMock, call, patch

from retail_sql import migrate


class ReaderLoginTests(unittest.TestCase):
    def setUp(self):
        self.secret = "Ra7!" + "a" * 48
        self.enterContext(patch.object(migrate, "password", return_value=self.secret))
        self.connect = self.enterContext(patch.object(migrate, "connect"))
        self.admin, self.reader = MagicMock(), MagicMock()
        self.connect.side_effect = [self.admin, self.reader]
        self.execute = self.admin.__enter__.return_value.execute
        self.reader.__enter__.return_value.execute.return_value.fetchval.return_value = migrate.READER
        self.output = self.enterContext(patch("sys.stdout", new_callable=io.StringIO))

    def server(self, matches, database_id=5):
        self.execute.return_value.fetchval.side_effect = ["Developer Edition", database_id, matches]

    def test_initial_setup_creates_database_and_login(self):
        self.server(matches=None, database_id=None)
        migrate.bootstrap()
        self.assertEqual(self.execute.call_args_list[3:], [
            call(f"CREATE DATABASE [{migrate.DATABASE}]"),
            call(f"CREATE LOGIN [{migrate.READER}] WITH PASSWORD = '{self.secret}'"),
        ])

    def test_normal_bootstrap_reports_mismatch_without_changing_login(self):
        self.server(matches=0)
        with self.assertRaisesRegex(RuntimeError, "--reset-reader-password") as error:
            migrate.bootstrap()
        self.assertNotIn(self.secret, str(error.exception))
        self.assertEqual(self.execute.call_count, 3)

    def test_reset_updates_password_and_checks_reader_without_loading(self):
        self.server(matches=0)
        with patch.object(migrate, "read_commerce") as commerce, patch.object(migrate, "read_gold") as gold:
            migrate.main(["--reset-reader-password"])
        commerce.assert_not_called()
        gold.assert_not_called()
        self.assertEqual(self.execute.call_args_list[3:], [
            call(f"ALTER LOGIN [{migrate.READER}] WITH PASSWORD = '{self.secret}'"),
        ])
        self.assertEqual(self.connect.call_args_list, [call(admin=True, master=True), call()])
        self.reader.__enter__.return_value.execute.assert_called_once_with("SELECT SUSER_SNAME()")
        self.assertNotIn(self.secret, self.output.getvalue())

    def test_matching_password_is_left_alone(self):
        self.server(matches=1)
        migrate.main(["--reset-reader-password"])
        self.assertEqual(self.execute.call_count, 3)

    def test_reset_requires_existing_login(self):
        self.server(matches=None)
        with self.assertRaisesRegex(RuntimeError, "existing"):
            migrate.main(["--reset-reader-password"])
        self.assertEqual(self.execute.call_count, 3)

    def test_reset_rejects_load_flags(self):
        for flag in ("--replace", "--commerce-only"):
            with self.subTest(flag=flag), patch("sys.stderr", new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as error:
                    migrate.main(["--reset-reader-password", flag])
                self.assertEqual(error.exception.code, 2)
        self.connect.assert_not_called()
