"""Source rectangles for original generated scrapbook materials (no pixel edits)."""
BOTANICAL = [
    ('tape-sage', '草木胶带', 'tape', [28,89,326,142]),
    ('tape-ochre', '麦田格纹', 'tape', [382,93,331,135]),
    ('tape-burgundy', '酒红碎花', 'tape', [735,88,334,142]),
    ('tape-blue', '海蓝条纹', 'tape', [1107,89,318,145]),
    ('fern', '压干蕨叶', 'flower', [61,295,273,373]),
    ('lavender', '薰衣草', 'flower', [463,302,170,372]),
    ('daisy', '白色小雏菊', 'flower', [789,326,245,339]),
    ('ginkgo', '金色银杏', 'flower', [1132,341,288,295]),
    ('rose', '旧玫瑰', 'flower', [53,693,281,332]),
    ('violet', '紫色野花', 'flower', [409,701,282,321]),
    ('maple', '秋日枫叶', 'flower', [741,678,333,347]),
    ('eucalyptus', '尤加利叶', 'flower', [1151,689,259,319]),
]
PAPER = [
    ('paper-ivory', '手撕象牙纸', 'paper', [16,38,360,353]),
    ('paper-kraft', '旧牛皮纸', 'paper', [393,40,339,354]),
    ('paper-grid', '泛黄方格纸', 'paper', [746,42,333,352]),
    ('paper-blue', '蓝色便笺', 'paper', [1105,47,319,344]),
    ('ticket', '旅行票根', 'keepsake', [21,445,364,234]),
    ('luggage-tag', '行李吊牌', 'keepsake', [388,394,328,366]),
    ('stamp', '植物邮票', 'keepsake', [783,428,258,293]),
    ('postmark', '邮戳印记', 'keepsake', [1120,422,310,298]),
    ('paperclip', '黄铜回形针', 'keepsake', [90,719,199,326]),
    ('lace', '棉质蕾丝', 'tape', [342,801,415,195]),
    ('wax-seal', '叶纹火漆', 'keepsake', [765,733,294,307]),
    ('bow', '棉线蝴蝶结', 'keepsake', [1077,754,345,288]),
]
MATERIALS = [
    dict(id=key, label=label, category=category, crop=crop,
         atlas=f'img/scrapbook/{atlas}-atlas.png', atlas_width=1448, atlas_height=1086)
    for atlas, records in [('botanical', BOTANICAL), ('paper', PAPER)]
    for key, label, category, crop in records
]
MATERIAL_IDS = frozenset(item['id'] for item in MATERIALS)
PAPERS = ('ivory', 'kraft', 'grid', 'blue')
