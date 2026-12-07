"""Portable prerequisites and reports must not leak external source directories."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import project_paths


class ProjectPathTests(unittest.TestCase):
    def test_external_input_reports_only_basename(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'project'
            root.mkdir()
            with patch.object(project_paths, 'ROOT', root):
                self.assertEqual(project_paths.report_path(root/'reports/build.json'), 'reports/build.json')
                self.assertEqual(project_paths.report_path(Path(folder)/'private/source.iso'), 'source.iso')

    def test_fonts_follow_system_directory_and_reject_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            fonts = Path(folder)/'Fonts'
            fonts.mkdir()
            (fonts/'arial.ttf').write_bytes(b'font')
            with patch.dict('os.environ', {'WINDIR':folder}):
                self.assertEqual(project_paths.font_path('arial.ttf'), str(fonts/'arial.ttf'))
                with self.assertRaises(ValueError):project_paths.font_path('../arial.ttf')
                with self.assertRaises(FileNotFoundError):project_paths.font_path('missing.ttf')


if __name__ == '__main__':
    unittest.main()
