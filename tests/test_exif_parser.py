"""EXIF 解析测试"""
import pytest
from pathlib import Path
from unittest.mock import patch, mock_open, MagicMock


class TestExifParser:
    """EXIF/GPS 解析测试"""

    def test_nonexistent_file(self):
        """不存在的文件返回 None"""
        from app.services.exif_parser import extract_gps
        result = extract_gps(Path("/nonexistent/file.jpg"))
        assert result is None

    def test_empty_exif_fallback(self):
        """无 GPS 信息的文件优雅降级"""
        from app.services.exif_parser import extract_gps

        with patch("exifread.process_file", return_value={}):
            with patch("pathlib.Path.exists", return_value=True):
                with patch("builtins.open", mock_open(read_data=b"fake")):
                    result = extract_gps(Path("fake.jpg"))
                    assert result is None

    def test_timestamp_extraction(self):
        """时间戳提取"""
        from app.services.exif_parser import extract_timestamp
        result = extract_timestamp(Path("/nonexistent.jpg"))
        assert result is None
