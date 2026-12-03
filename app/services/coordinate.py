"""坐标转换服务 — GCJ-02 ↔ WGS-84

照片GPS原始数据是WGS-84坐标系，但高德/百度地图在中国使用GCJ-02（火星坐标）。
本模块提供反向转换：将GCJ-02坐标转回WGS-84，以统一使用OpenStreetMap。

核心算法来自公开的逆向工程实现，精度约±5m。
"""
import math
from typing import Tuple


def gcj02_to_wgs84(lat: float, lng: float) -> Tuple[float, float]:
    """GCJ-02（火星坐标）→ WGS-84 转换

    Args:
        lat: GCJ-02 纬度
        lng: GCJ-02 经度

    Returns:
        (wgs84_lat, wgs84_lng)
    """
    a = 6378245.0
    ee = 0.00669342162296594323

    def _transform_lat(x: float, y: float) -> float:
        ret = (-100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y +
               0.1 * x * y + 0.2 * math.sqrt(abs(x)))
        ret += ((20.0 * math.sin(6.0 * x * math.pi) +
                 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0)
        ret += ((20.0 * math.sin(y * math.pi) +
                 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0)
        ret += ((160.0 * math.sin(y / 12.0 * math.pi) +
                 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0)
        return ret

    def _transform_lng(x: float, y: float) -> float:
        ret = (300.0 + x + 2.0 * y + 0.1 * x * x +
               0.1 * x * y + 0.1 * math.sqrt(abs(x)))
        ret += ((20.0 * math.sin(6.0 * x * math.pi) +
                 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0)
        ret += ((20.0 * math.sin(x * math.pi) +
                 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0)
        ret += ((150.0 * math.sin(x / 12.0 * math.pi) +
                 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0)
        return ret

    def _out_of_china(lat: float, lng: float) -> bool:
        return lng < 72.004 or lng > 137.8347 or lat < 0.8293 or lat > 55.8271

    if _out_of_china(lat, lng):
        return lat, lng

    d_lat = _transform_lat(lng - 105.0, lat - 35.0)
    d_lng = _transform_lng(lng - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = math.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((a * (1 - ee)) / (magic * sqrt_magic) * math.pi)
    d_lng = (d_lng * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * math.pi)

    return round(lat - d_lat, 6), round(lng - d_lng, 6)


def wgs84_to_gcj02(lat: float, lng: float) -> Tuple[float, float]:
    """WGS-84 → GCJ-02（正向转换，保留用于兼容）

    迭代法：利用 gcj02_to_wgs84 的反向逼近
    """
    # 使用迭代逼近法：从 GCJ-02 点开始，计算对应的 WGS-84，
    # 然后取差值应用于原始 WGS-84 点
    import math as _m
    EPS = 1e-6
    a = 6378245.0
    ee = 0.00669342162296594323

    def _out_of_china(lat, lng):
        return lng < 72.004 or lng > 137.8347 or lat < 0.8293 or lat > 55.8271

    def _transform_lat(x, y):
        ret = (-100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y +
               0.1 * x * y + 0.2 * _m.sqrt(abs(x)))
        ret += ((20.0 * _m.sin(6.0 * x * _m.pi) +
                 20.0 * _m.sin(2.0 * x * _m.pi)) * 2.0 / 3.0)
        ret += ((20.0 * _m.sin(y * _m.pi) +
                 40.0 * _m.sin(y / 3.0 * _m.pi)) * 2.0 / 3.0)
        ret += ((160.0 * _m.sin(y / 12.0 * _m.pi) +
                 320.0 * _m.sin(y * _m.pi / 30.0)) * 2.0 / 3.0)
        return ret

    def _transform_lng(x, y):
        ret = (300.0 + x + 2.0 * y + 0.1 * x * x +
               0.1 * x * y + 0.1 * _m.sqrt(abs(x)))
        ret += ((20.0 * _m.sin(6.0 * x * _m.pi) +
                 20.0 * _m.sin(2.0 * x * _m.pi)) * 2.0 / 3.0)
        ret += ((20.0 * _m.sin(x * _m.pi) +
                 40.0 * _m.sin(x / 3.0 * _m.pi)) * 2.0 / 3.0)
        ret += ((150.0 * _m.sin(x / 12.0 * _m.pi) +
                 300.0 * _m.sin(x / 30.0 * _m.pi)) * 2.0 / 3.0)
        return ret

    if _out_of_china(lat, lng):
        return lat, lng

    d_lat = _transform_lat(lng - 105.0, lat - 35.0)
    d_lng = _transform_lng(lng - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * _m.pi
    magic = _m.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = _m.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((a * (1 - ee)) / (magic * sqrt_magic) * _m.pi)
    d_lng = (d_lng * 180.0) / (a / sqrt_magic * _m.cos(rad_lat) * _m.pi)

    return round(lat + d_lat, 6), round(lng + d_lng, 6)
