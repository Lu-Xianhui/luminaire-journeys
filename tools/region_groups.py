"""Regroup Natural Earth 5.1.1's administrative units for the journal masthead."""

CHINA = {
    "BJ": 11, "TJ": 12, "HE": 13, "SX": 14, "NM": 15, "LN": 21, "JL": 22, "HL": 23,
    "SH": 31, "JS": 32, "ZJ": 33, "AH": 34, "FJ": 35, "JX": 36, "SD": 37, "HA": 41,
    "HB": 42, "HN": 43, "GD": 44, "GX": 45, "HI": 46, "X01~": 46, "CQ": 50, "SC": 51,
    "GZ": 52, "YN": 53, "XZ": 54, "SN": 61, "GS": 62, "QH": 63, "NX": 64, "XJ": 65,
}

# England: ceremonial counties. Wales: preserved counties. Scotland: council areas.
# Northern Ireland: group the 26 legacy districts into their 11 modern counterparts.
# These are approximate illustration areas, particularly around reorganised councils.
UK = {
    "ENG": {
        "bedfordshire": "BDF CBF LUT", "berkshire": "BRC RDG SLG WBK WNM WOK",
        "bristol": "BST", "buckinghamshire": "BKM MIK", "cambridgeshire": "CAM PTE",
        "cheshire": "CHE CHW HAL WRT", "city-of-london": "LND", "cornwall": "CON IOS",
        "cumbria": "CMA", "derbyshire": "DBY DER", "devon": "DEV PLY TOB",
        "dorset": "DOR BMH POL", "county-durham": "DUR DAL HPL STT",
        "east-riding-of-yorkshire": "ERY KHL", "east-sussex": "ESX BNH", "essex": "ESS SOS THR",
        "gloucestershire": "GLS SGC",
        "greater-london": "BDG BEN BEX BNE BRY CMD CRY EAL ENF GRE HAV HCK HIL HMF HNS HRW HRY ISL KEC KTT LBH LEW MRT NWM RDB RIC STN SWK TWH WFT WND WSM",
        "greater-manchester": "BOL BUR MAN OLD RCH SKP SLF TAM TRF WGN", "hampshire": "HAM POR STH",
        "herefordshire": "HEF", "hertfordshire": "HRT", "isle-of-wight": "IOW", "kent": "KEN MDW",
        "lancashire": "LAN BBD BPL", "leicestershire": "LEC LCE", "lincolnshire": "LIN NEL NLN",
        "merseyside": "KWL LIV SFT SHN WRL", "norfolk": "NFK",
        "north-yorkshire": "NYK MDB RCC YOR", "northamptonshire": "NTH", "northumberland": "NBL",
        "nottinghamshire": "NTT NGM", "oxfordshire": "OXF", "rutland": "RUT",
        "shropshire": "SHR TFW", "somerset": "SOM NSM BAS", "south-yorkshire": "BNS DNC ROT SHF",
        "staffordshire": "STS STE", "suffolk": "SFK", "surrey": "SRY",
        "tyne-and-wear": "GAT NET NTY SND STY", "warwickshire": "WAR",
        "west-midlands": "BIR COV DUD SAW SOL WLL WLV", "west-sussex": "WSX",
        "west-yorkshire": "BRD CLD KIR LDS WKF", "wiltshire": "WIL SWD", "worcestershire": "WOR",
    },
    "WLS": {
        "clwyd": "CWY DEN FLN WRX", "dyfed": "CGN CMN PEM", "gwent": "BGW CAY MON NWP TOF",
        "gwynedd": "AGY GWN", "mid-glamorgan": "BGE MTY RCT", "powys": "POW",
        "south-glamorgan": "CRF VGL", "west-glamorgan": "NTL SWA",
    },
    "SCT": {
        "aberdeen-city": "ABE", "aberdeenshire": "ABD", "angus": "ANS", "argyll-and-bute": "AGB",
        "city-of-edinburgh": "EDH", "clackmannanshire": "CLK", "dumfries-and-galloway": "DGY",
        "dundee-city": "DND", "east-ayrshire": "EAY", "east-dunbartonshire": "EDU",
        "east-lothian": "ELN", "east-renfrewshire": "ERW", "falkirk": "FAL", "fife": "FIF",
        "glasgow-city": "GLG", "highland": "HLD", "inverclyde": "IVC", "midlothian": "MLN",
        "moray": "MRY", "na-h-eileanan-siar": "ELS", "north-ayrshire": "NAY",
        "north-lanarkshire": "NLK", "orkney-islands": "ORK", "perth-and-kinross": "PKN",
        "renfrewshire": "RFW", "scottish-borders": "SCB", "shetland-islands": "ZET",
        "south-ayrshire": "SAY", "south-lanarkshire": "SLK", "stirling": "STG",
        "west-dunbartonshire": "WDU", "west-lothian": "WLN",
    },
    "NIR": {
        "antrim-and-newtownabbey": "ANT NTA", "ards-and-north-down": "ARD NDN",
        "armagh-city-banbridge-and-craigavon": "ARM BNB CGV", "belfast": "BFS",
        "causeway-coast-and-glens": "BLY CLR LMV MYL", "derry-city-and-strabane": "DRY STB",
        "fermanagh-and-omagh": "FER OMH", "lisburn-and-castlereagh": "LSB CSR",
        "mid-and-east-antrim": "BLA CKF LRN", "mid-ulster": "CKT DGN MFT",
        "newry-mourne-and-down": "NYM DOW",
    },
}
UK_CODES = {
    code: f"GB-{nation}-{group}"
    for nation, groups in UK.items() for group, parts in groups.items() for code in parts.split()
}

# Prefer large first-level regions over individual metropolitan departments and provinces.
REGION_NAMES = {
    "FR-ARA": "奥弗涅-罗讷-阿尔卑斯", "FR-BFC": "勃艮第-弗朗什-孔泰", "FR-BRE": "布列塔尼",
    "FR-COR": "科西嘉", "FR-CVL": "中央-卢瓦尔河谷", "FR-GES": "大东部", "FR-GUA": "瓜德罗普",
    "FR-GUF": "法属圭亚那", "FR-HDF": "上法兰西", "FR-IDF": "法兰西岛", "FR-LRE": "留尼汪",
    "FR-MAY": "马约特", "FR-MTQ": "马提尼克", "FR-NAQ": "新阿基坦", "FR-NOR": "诺曼底",
    "FR-OCC": "奥克西塔尼", "FR-PAC": "普罗旺斯-阿尔卑斯-蓝色海岸", "FR-PDL": "卢瓦尔河地区",
    "IT-21": "皮埃蒙特", "IT-23": "瓦莱达奥斯塔", "IT-25": "伦巴第", "IT-32": "特伦蒂诺-上阿迪杰",
    "IT-34": "威尼托", "IT-36": "弗留利-威尼斯朱利亚", "IT-42": "利古里亚", "IT-45": "艾米利亚-罗马涅",
    "IT-52": "托斯卡纳", "IT-55": "翁布里亚", "IT-57": "马尔凯", "IT-62": "拉齐奥", "IT-65": "阿布鲁佐",
    "IT-67": "莫利塞", "IT-72": "坎帕尼亚", "IT-75": "普利亚", "IT-77": "巴西利卡塔",
    "IT-78": "卡拉布里亚", "IT-82": "西西里", "IT-88": "撒丁",
    "ES-AN": "安达卢西亚", "ES-AR": "阿拉贡", "ES-AS": "阿斯图里亚斯", "ES-CB": "坎塔布里亚",
    "ES-CE": "休达", "ES-ML": "梅利利亚", "ES-CL": "卡斯蒂利亚-莱昂", "ES-CM": "卡斯蒂利亚-拉曼恰",
    "ES-CN": "加那利群岛", "ES-CT": "加泰罗尼亚", "ES-EX": "埃斯特雷马杜拉", "ES-GA": "加利西亚",
    "ES-LO": "拉里奥哈", "ES-MD": "马德里", "ES-MU": "穆尔西亚", "ES-NA": "纳瓦拉", "ES-PM": "巴利阿里群岛",
    "ES-PV": "巴斯克", "ES-VC": "瓦伦西亚",
}


def area_code(row, frequencies):
    country = row["adm0_a3"]
    iso = row["iso_3166_2"].strip()
    if country == "CHN":
        return "CN-" + str(CHINA[iso[3:]])
    if country in ("TWN", "HKG", "MAC"):
        return {"TWN": "CN-71", "HKG": "CN-81", "MAC": "CN-82"}[country]
    if country == "GBR":
        return UK_CODES[iso[3:]]
    if country in ("ITA", "ESP", "FRA"):
        if country == "ESP" and row["region"] == "Melilla":
            return "ES-ML"
        region = row["region_cod"].strip().replace(".", "-")
        assert region in REGION_NAMES, region
        return region
    if frequencies[iso] == 1 and iso and "~" not in iso and not iso.startswith("-"):
        return iso
    return row["adm1_code"]
