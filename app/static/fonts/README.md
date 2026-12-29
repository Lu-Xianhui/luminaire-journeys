# Luminaire 字体来源

所有字体从本项目的本地 Flask 服务加载；没有 Google Fonts 或第三方字体 CDN 的运行时请求。未安装或替换 Windows 系统字体。

| 字体 | 作者 / 来源 | 用途 | 授权 |
| --- | --- | --- | --- |
| Pinyon Script | The Pinyon Project Authors / Google Fonts | 导航字标及英文书写体后备 | `pinyonscript-OFL.txt`，SIL OFL 1.1 |
| IM Fell English | Igino Marini / Google Fonts | 英文印刷书眉、标题与标注（排除阿拉伯数字避免 17 世纪不等高数字） | `imfellenglish-OFL.txt`，SIL OFL 1.1 |
| 汇文明朝体 GBK | Terry Wang / `@fontpkg/huiwen-mincho-gbk` | 复古活字印刷标题、按钮、界面导览、邮戳编号与等高日期数字 | `huiwen-mincho-LICENSE-README.md`，开源可商用 |
| Ma Shan Zheng | Google Fonts / MaShanZheng 项目 | 中文书法大标题、题签与中文引文 | `ma-shan-zheng-OFL.txt`，SIL OFL 1.1 |
| 霞鹜文楷 GB 1.522 | LXGW，基于 FONTWORKS Klee One，采用 G 源字形 | 手账正文、照片配文、手写备注与输入区 | `wenkai-gb-OFL.txt`，SIL OFL 1.1 |
| Klee One | 日本 FONTWORKS | `lang="ja"` 的日语原文和出处 | `klee-one-OFL.txt`，SIL OFL 1.1 |

英文精确下载地址与 SHA-256 记录在 `sources.json`，第二轮中日文字体记录在 `cjk-sources.json`。汇文明朝体、霞鹜文楷 GB、Ma Shan Zheng、Klee One 均已按 unicode-range 分片并接入 `typography.css` 与地图视图。

字体仅转换为 WOFF2 并按 unicode-range 分片，未重绘字形。文楷 GB、Ma Shan Zheng、Klee One 的核心分片分别为 394,256、402,284、292,684 字节，其余字形按需加载。原始字体的作者、版权、名称和授权元数据保留在各分片中。

中文界面和中文引文使用简体排印；日语引文保留原文，用 `lang="ja"` 单独指定日本字体，避免用中文字形绘制日语。英文设计和字标图像未改。

封面和首页的大字是另外制作的 `img/luminaire-wordmark-v1.png`，是 AI 生成的定制字标图像，不是这些字体的字形或完整新字体。

当前构建脚本位于项目上级 `plans/design-audit-20260906/cjk-refinement/prepare_cjk.py`。`prepare_type.py` 是第一轮历史版本。字体处理工具独立存放在项目 `tmp` 中，不属于应用运行依赖。
