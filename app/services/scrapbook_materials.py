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
CHINESE_CLASSICAL = [
    ('tape-porcelain', '青花缠枝胶带', 'tape', [29,111,230,82]),
    ('tape-cloud-gold', '朱红祥云胶带', 'tape', [317,111,229,82]),
    ('paper-xuan-gold', '洒金宣纸片', 'paper', [605,66,232,170]),
    ('paper-folding-fan', '仿古折扇笺', 'paper', [886,74,244,156]),
    ('cn-plum', '压干红梅枝', 'flower', [53,320,171,222]),
    ('cn-bamboo', '压干竹叶枝', 'flower', [341,322,188,223]),
    ('cn-osmanthus', '压干金桂枝', 'flower', [624,329,193,207]),
    ('cn-camellia', '淡粉山茶花', 'flower', [894,343,219,184]),
    ('cn-seal', '朱砂回纹闲章', 'keepsake', [63,634,162,163]),
    ('cn-jade-pendant', '青玉平安扣', 'keepsake', [369,607,128,210]),
    ('cn-brass-clip', '云纹铜书签夹', 'keepsake', [658,607,124,217]),
    ('cn-silk-knot', '酒红中国结', 'keepsake', [957,605,102,218]),
]
VICTORIAN = [
    ('tape-victorian-rose', '维多利亚玫瑰胶带', 'tape', [31,106,227,76]),
    ('lace-scalloped', '钩花扇贝蕾丝', 'tape', [315,106,234,76]),
    ('ribbon-velvet-green', '墨绿丝绒缎带', 'tape', [603,107,235,74]),
    ('paper-victorian-label', '雕花椭圆标签', 'paper', [894,59,228,172]),
    ('victorian-key', '古铜雕花钥匙', 'keepsake', [33,386,222,92]),
    ('victorian-compass', '黄铜怀表罗盘', 'keepsake', [345,320,174,224]),
    ('victorian-frame', '镂空雕花相框', 'keepsake', [621,312,198,241]),
    ('victorian-quill', '象牙鹅毛笔', 'keepsake', [911,318,194,230]),
    ('victorian-butterfly', '蓝黄凤蝶标本', 'flower', [31,628,226,186]),
    ('victorian-gold-seal', '鎏金玫瑰火漆', 'keepsake', [353,637,160,168]),
    ('victorian-brooch', '珍珠雕花胸针', 'keepsake', [631,656,178,130]),
    ('victorian-envelope', '火漆折叠信封', 'keepsake', [899,641,219,160]),
]
TRAVEL_JOURNEY = [
    ('tape-stamp-strip', '山林邮票胶带', 'tape', [24,102,243,87]),
    ('tape-travel-route', '星轨航线胶带', 'tape', [308,102,246,86]),
    ('travel-boarding-ticket', '朱红边票根', 'keepsake', [596,81,248,129]),
    ('paper-kraft-pocket', '牛皮纸票夹袋', 'paper', [913,59,190,171]),
    ('travel-camera', '复古胶片相机', 'keepsake', [26,358,237,147]),
    ('travel-suitcase', '皮质复古旅箱', 'keepsake', [322,342,220,180]),
    ('travel-tram', '欧式复古电车', 'keepsake', [595,353,250,159]),
    ('travel-compass-stamp', '墨蓝指南针印', 'keepsake', [904,328,208,209]),
    ('travel-seashell', '海滨扇贝壳', 'keepsake', [47,630,194,181]),
    ('travel-film-strip', '35mm复古胶卷', 'keepsake', [307,665,250,110]),
    ('travel-coffee-stain', '咖啡杯水渍印', 'keepsake', [622,629,195,186]),
    ('travel-sailboat-stamp', '帆船海景邮票', 'keepsake', [934,633,148,176]),
]
MATERIALS = [
    dict(id=key, label=label, category=category, collection=collection, crop=crop,
         atlas=f'img/scrapbook/{atlas}-atlas.png', atlas_width=width, atlas_height=height)
    for atlas, collection, width, height, records in [
        ('botanical', 'classic-base', 1448, 1086, BOTANICAL),
        ('paper', 'classic-base', 1448, 1086, PAPER),
        ('chinese-classical', 'chinese', 1152, 864, CHINESE_CLASSICAL),
        ('victorian', 'victorian', 1152, 864, VICTORIAN),
        ('travel-journey', 'travel', 1152, 864, TRAVEL_JOURNEY),
    ]
    for key, label, category, crop in records
]
MATERIAL_IDS = frozenset(item['id'] for item in MATERIALS)
PAPERS = ('pure', 'ivory', 'mist', 'blue', 'sage', 'parchment', 'washi', 'song', 'gilded', 'victorian', 'botanical', 'kraft', 'grid')
RULINGS = ('blank', 'grid', 'lined', 'dot', 'vertical')
