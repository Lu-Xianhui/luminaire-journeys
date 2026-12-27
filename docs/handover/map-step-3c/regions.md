# 地图扉页 · 全球地域插画

[返回路线交接](README.md) · [插画源文件](../../../app/static/img/regions/detail) · [离线匹配代码](../../../app/services/region_atlas.py) · [测试](../../../tests/test_region_atlas.py)

打开一段跨地区旅程，点击题图下方地名两侧的箭头，即可翻看途经地区。主画、风景邮票、朱色轮廓章和地名会一起更换，地图视角和路线保持原样。

![八地样例的第一张为京都府，主画是清水寺与红枫](kyoto.jpg)
![翻到新南威尔士州，主画、邮票、轮廓章和地名同时更新](new-south-wales.jpg)

## 覆盖范围

离线索引覆盖 **248 个国家和地区分组、4,219 个地理分区**。共 529 幅插画，分成 231 幅分区专属主画、244 幅国家或属地主画、54 幅风景邮票。分区总数表示可区分的地点数量，不能当作独立画稿数量。

| 范围 | 主画 | 划分方式 |
| --- | ---: | --- |
| 中国 | 34 | 省级 |
| 日本 | 47 | 都道府县 |
| 美国 | 51 | 50 州及华盛顿特区 |
| 英国 | 99 | 英格兰 48 个名誉郡、威尔士 8 个保留郡、苏格兰 32 个议会区、北爱尔兰 11 个区 |
| 其余地区 | 244 | 使用所在国家或属地的主画，配以分区地名、轮廓章和按地形选取的邮票。法国、意大利、西班牙等按大区归并 |

例如巴黎和尼斯共用法国主画，各自显示法兰西岛和普罗旺斯一带的名称、轮廓及风景邮票。京都与大阪各有自己的主画。原有 41 个大区主题仍提供页面风格和缺图回退。

## 选择与回退

- [旅程题图选择](../../../app/services/region_illustration.py) 优先统计已定位照片。只有照片全部缺少有效定位时才使用手记坐标。照片多的地区排在前面，数量相同优先选坐标中位点所在地区，再按代码排序。
- [离线索引](../../../app/data/region-atlas.zip) 只含公开边界及其衍生信息。服务按需读取 3 度网格，最多缓存 48 块。每次旅程统计结束后释放坐标备忘，不上传照片或坐标用于选图。
- 优先取包含坐标的多边形，未命中时尝试约 2.5 公里内的最近边界。小岛、临海、行政区交界及近期调整过的分区可能有偏差。邮戳取最大连片陆地的简化轮廓，仅供装饰。
- [页面模板](../../../app/templates/journal/map_view.html)、[样式](../../../app/static/css/region-plates.css) 和 [切换脚本](../../../app/static/js/region-plates.js) 按需加载画面。无定位、索引缺失或图片加载失败时仍可显示旧版插图。

## 素材与维护

使用内置 ImageGen 生成 50 张 PNG 图集，连同清单和提示词约 169 MiB。各目录的 `manifest.json` 记录原图尺寸、显示范围和描述。需要为现有分区补画时，可在清单中加入与 `catalog.json` 一致的分区代码，加载时优先取该画。保留原图，浏览器通过清单定位画面。

| 图集 | 画面数 | 完整提示词 |
| --- | ---: | --- |
| 中日 | 81 | [asia](../../../app/static/img/regions/detail/asia/prompts.json) |
| 美国 | 51 | [us](../../../app/static/img/regions/detail/us/prompts.json) |
| 英国 | 99 | [uk](../../../app/static/img/regions/detail/uk/prompts.json) |
| 欧亚其余地区 | 102 | [eurasia](../../../app/static/img/regions/detail/eurasia/prompts.json) |
| 非洲、极地和岛屿 | 64 | [africa](../../../app/static/img/regions/detail/africa/prompts.json) |
| 美洲和大洋洲 | 78 | [americas](../../../app/static/img/regions/detail/americas/prompts.json) |
| 全球风景邮票 | 54 | [world](../../../app/static/img/regions/detail/world/prompts.json) |

边界来自 [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) 公有领域数据，比例尺为千万分之一，采用 5.1.1 版本。将 4,596 条原始行政区记录按 [归并表](../../../tools/region_groups.py) 整理成当前索引。正常运行直接读取仓库内的 ZIP，无需地理信息库。

重建时另备含 `pyshp`、`shapely 2` 和 `opencc-python-reimplemented` 的开发环境。按 [构建脚本](../../../tools/build_region_atlas.py) 开头说明准备四份原始 ZIP，脚本会先核对 SHA-256。以下命令在项目根目录执行，第二条使用项目虚拟环境。

```powershell
python tools/build_region_atlas.py <原始数据目录>
.\.venv\Scripts\python.exe -m pytest -q tests/test_region_atlas.py
```

## 验收

自动检查覆盖全目录的可用主画、邮票、轮廓、图集尺寸和裁切范围，另用 34 组公开坐标抽查，包括海面和离岛。已验证无图集回退、手记坐标回退以及同一大区内的多地点选择。浏览器样例包含京都府、新南威尔士州、圣保罗州、法兰西岛、大伦敦、首尔、加利福尼亚州和西开普省。另以香港公开车站完成 [桌面](regions-and-transit.jpg) 和 [390 像素手机](regions-mobile.jpg) 公交候选切换，控制台无错误。
