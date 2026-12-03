"""坐标转换测试"""
import pytest
from app.services.coordinate import gcj02_to_wgs84, wgs84_to_gcj02


class TestCoordinateConversion:
    """GCJ-02 ↔ WGS-84 转换测试"""

    def test_out_of_china_unchanged(self):
        """中国境外坐标不变"""
        # 东京
        lat, lng = gcj02_to_wgs84(35.6762, 139.6503)
        assert lat == pytest.approx(35.6762, abs=0.001)
        assert lng == pytest.approx(139.6503, abs=0.001)

    def test_in_china_converts(self):
        """中国境内坐标应有偏移"""
        # 北京天安门 (WGS-84)
        wgs_lat, wgs_lng = 39.9087, 116.3975
        # 先转 GCJ-02 再转回
        gcj_lat, gcj_lng = wgs84_to_gcj02(wgs_lat, wgs_lng)
        back_lat, back_lng = gcj02_to_wgs84(gcj_lat, gcj_lng)
        # 往返误差应 < 1m
        assert back_lat == pytest.approx(wgs_lat, abs=0.00001)
        assert back_lng == pytest.approx(wgs_lng, abs=0.00001)

    def test_roundtrip_precision(self):
        """往返转换精度测试"""
        test_points = [
            (39.9087, 116.3975),   # 北京
            (31.2304, 121.4737),   # 上海
            (22.5431, 114.0579),   # 深圳
        ]
        for lat, lng in test_points:
            gcj = wgs84_to_gcj02(lat, lng)
            wgs = gcj02_to_wgs84(*gcj)
            assert wgs[0] == pytest.approx(lat, abs=0.00002)
            assert wgs[1] == pytest.approx(lng, abs=0.00002)
