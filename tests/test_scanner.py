from pathlib import Path

from app.services.scanner import collect_photos, generate_tree, suggest_groups


def test_local_grouping_prefers_curated_folder(tmp_path: Path):
    trip = tmp_path / "2025.2日本"
    curated = trip / "日志用"
    curated.mkdir(parents=True)
    (curated / "one.jpg").write_bytes(b"photo")
    alternatives = ("原始文件合集", "资料", "攻略", "行程安排")
    for name in alternatives:
        folder = trip / name
        folder.mkdir()
        (folder / f"{name}.jpg").write_bytes(b"photo")

    groups = suggest_groups(tmp_path)
    assert len(groups) == 1
    assert groups[0]["paths"] == ["2025.2日本/日志用"]
    assert set(groups[0]["excluded"]) == {
        f"2025.2日本/{name}" for name in alternatives
    }


def test_human_named_photo_folders_are_never_silently_dropped(tmp_path: Path):
    names = ("资料", "攻略", "行程安排", "原始文件合集", "签证")
    for name in names:
        folder = tmp_path / name
        folder.mkdir()
        (folder / f"{name}.jpg").write_bytes(b"photo")

    groups = suggest_groups(tmp_path)
    previewed = {
        path
        for group in groups
        for path in [*group.get("paths", []), *group.get("excluded", [])]
    }

    assert previewed == set(names)
    assert all(group["paths"] == [group["name"]] for group in groups)


def test_technical_cache_group_is_visible_and_recoverable(tmp_path: Path):
    cache = tmp_path / "thumbnail_cache"
    cache.mkdir()
    (cache / "preview.jpg").write_bytes(b"photo")

    groups = suggest_groups(tmp_path)

    assert groups == [
        {
            "name": "thumbnail_cache",
            "paths": [],
            "excluded": ["thumbnail_cache"],
            "reason": "疑似缓存或缩略图目录，暂不导入；可在预览中恢复",
        }
    ]


def test_collect_photos_skips_hidden_cache(tmp_path: Path):
    (tmp_path / "album").mkdir()
    (tmp_path / "album" / "one.jpg").write_bytes(b"photo")
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "cached.jpg").write_bytes(b"photo")
    assert [item.name for item in collect_photos(tmp_path)] == ["one.jpg"]


def test_tree_makes_zip_import_route_explicit(tmp_path: Path):
    (tmp_path / "old-album.zip").write_bytes(b"zip-placeholder")

    tree = generate_tree(tmp_path)

    assert "1 ZIPs" in tree
    assert "请从“收进照片”导入" in tree


def test_converted_jpg_copies_are_previewed_but_excluded_by_default(tmp_path: Path):
    trip = tmp_path / "HongKong"
    converted = trip / "converted_jpgs"
    converted.mkdir(parents=True)
    (trip / "IMG_6590.HEIC").write_bytes(b"original")
    (converted / "IMG_6590.jpg").write_bytes(b"derived")

    groups = suggest_groups(tmp_path)

    assert groups[0]["paths"] == ["HongKong"]
    assert groups[0]["excluded"] == ["HongKong/converted_jpgs"]
    assert "JPG 副本已暂不导入" in groups[0]["reason"]


def test_only_available_converted_jpgs_are_not_excluded(tmp_path: Path):
    converted = tmp_path / "OldAlbum" / "converted_jpgs"
    converted.mkdir(parents=True)
    (converted / "only-copy.jpg").write_bytes(b"only available image")

    groups = suggest_groups(tmp_path)

    assert groups[0]["paths"] == ["OldAlbum"]
    assert groups[0]["excluded"] == []
