"""
statistical_ranker.py - Statistical TF-IDF, N-gram Collocation Mining, & Composite Complaint Ranker.

Implements:
1. TF (Term Frequency) and Document Frequency (DF) computation.
2. Smooth TF-IDF: TF * (ln((1 + N) / (1 + DF)) + 1.0)
3. N-gram Collocation Miner (Bi-grams & Tri-grams with Pointwise Mutual Information / PMI).
4. Domain Severity Weighting (W_domain: 1.0 ~ 2.5) and Composite Complaint Score (CCS).
5. Top 30 Complaint Keywords Ranking Matrix generator with exact counts, percentages, mean DSI, and sample quotes.

Zero external runtime dependencies. Standard library only (math, collections, re, json, heapq).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

# Ensure project root in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from scripts.domain_tokenizer import BASE_AUTOMOTIVE_LEXICON, DomainTokenizer
    from scripts.sentiment_engine import SentimentEngine
except ImportError:
    from domain_tokenizer import BASE_AUTOMOTIVE_LEXICON, DomainTokenizer
    from sentiment_engine import SentimentEngine


_WHITESPACE_RE = re.compile(r"\s+")

# Stopwords to filter from ranking
KOREAN_STOPWORDS: Set[str] = {
    "이", "그", "저", "것", "수", "등", "및", "더", "때", "곳", "개", "번", "건",
    "차", "차량", "전기차", "있는", "하는", "되는", "해서", "하고", "하면", "는데",
    "에서", "으로", "까지", "부터", "대한", "관련", "대해", "위해", "통해", "경우",
    "정도", "수준", "상태", "문제", "현상", "후기", "생각", "진짜", "너무", "그냥",
    "오늘", "어제", "내일", "지금", "이번", "지난", "어떤", "어떻게", "왜", "누가",
    "하다", "되다", "있다", "없다", "같다", "보다", "보다가", "보고", "봤다"
}

# Domain Severity Weight Map (W_domain: 1.0 ~ 2.5)
DOMAIN_SEVERITY_MAP: Dict[str, float] = {
    # Critical Safety Hazard (W = 2.5)
    "지하주차장 입차거부": 2.5, "지하주차장입차거부": 2.5, "배트맨타이어 웻그립": 2.5, "배트맨타이어": 2.5,
    "움직이는 시한폭탄": 2.5, "시한폭탄": 2.5, "화재 테러범": 2.5, "불쇼": 2.5, "화재": 2.5,
    "BMS 20% 벽돌방전": 2.5, "벽돌방전": 2.5, "벽돌": 2.5, "빗길 맨홀 피쉬테일": 2.5,
    "피쉬테일": 2.5, "경사로 오토홀드 롤백": 2.5, "롤백": 2.5, "롤백 덜컹": 2.5,
    "DiPilot 팬텀브레이킹": 2.5, "팬텀브레이킹": 2.5, "유령급제동": 2.5, "황천길 익스프레스": 2.5,
    "1톤 화물 출력쓰로틀": 2.5, "등판불능": 2.5, "급발진": 2.5,
    "ICCU 폭탄": 2.5, "ICCU 터짐": 2.5, "ICCU": 2.5, "통합충전제어장치": 2.5,
    "파라시스 폭탄": 2.5, "파라시스": 2.5, "옥토밸브 사망": 2.5, "옥토밸브": 2.5,
    "얼음방 에디션": 2.5, "냉동고 타이칸": 2.5, "PTC히터": 2.2,
    "전손 폭탄": 2.5, "7천만원 전손": 2.5, "하부 긁힘 2천만 원": 2.5, "배터리 전손": 2.5,
    "벽돌 페달": 2.5, "볼트 화재": 2.5, "정신병 와이퍼": 2.5,

    # Severe Breakdown & Hardware Failure (W = 2.0)
    "혹한기 굼벵이충전": 2.0, "굼벵이충전": 2.0, "환경부 PLC 통신튕김": 2.0, "환경부 튕김": 2.0,
    "세션튕김": 2.0, "통신 락": 2.0, "통신에러": 2.0, "충전건 락 결빙고착": 2.0,
    "충전건고착": 2.0, "물림 현상": 2.0, "12V 저전압 배터리방전": 2.0, "12V방전": 2.0,
    "오르막 젖은노면 휠스핀": 2.0, "수막현상": 2.0, "휠스핀": 2.0, "거북이모드": 2.0,
    "열쓰로틀링": 2.0, "저SoC 급경사 출력저하": 2.0, "짱깨차": 2.0, "짱차": 2.0,
    "바퀴달린 알리익스프레스": 2.0, "알리트럭": 2.0, "짱트럭": 2.0,
    "스펀지 브레이크": 2.2, "허당 브레이크": 2.2, "자석 핸들": 2.2,
    "뒤유리 걸레짝": 2.2, "블라인드 에디션": 2.2, "완속 반토막 패치": 2.2,
    "티캠 먹통": 2.2, "할증 폭탄": 2.2, "램프 꽂힘": 2.2, "마른 와이퍼질": 2.2,
    "원격주차 휠스킨": 2.0, "휠빵": 2.0, "진흙 반죽": 2.0, "뱀파이어 드레인": 2.0,
    "눈꽃 마크": 2.0, "귀신 소리": 2.0, "블핸 퇴짜": 2.0, "하이테크 유배": 2.0,
    "골병 승차감": 2.0, "CCU 사망": 2.2, "얼티엄 벽돌": 2.2,

    # High Friction & Social Conflicts (W = 1.5)
    "기계식주차 중량초과": 1.5, "기계식주차": 1.5, "중량초과": 1.5, "중고차 감가폭탄": 1.5,
    "감가폭탄": 1.5, "조립단차 웨더스트립누수": 1.5, "단차누수": 1.5, "단차": 1.5,
    "누수": 1.5, "N단 중립 이중주차불가": 1.5, "이중주차불가": 1.5, "부품수급 AS 3개월": 1.5,
    "부품수급": 1.5, "공조기 습기제거불능": 1.5, "디프로스트": 1.5, "하부볼트 붉은녹부식": 1.5,
    "하부부식": 1.5, "완속충전기 7kW 세션중단": 1.5, "블레이드배터리 화재공포": 1.8,
    "슈차 지옥": 1.8, "DC콤보 벽돌": 1.8, "테슬람": 1.8, "단차 감성": 1.5,

    # Operational Discomfort (W = 1.2)
    "3D 어라운드뷰 왜곡": 1.2, "어라운드뷰": 1.2, "어안렌즈": 1.2, "프레임드랍": 1.2,
    "초음파센서 고스트비핑": 1.2, "고스트비핑": 1.2, "오토와이퍼 채터링소음": 1.2,
    "채터링소음": 1.2, "통풍시트 풍량미흡": 1.2, "UI 한글화 번역오류": 1.2,
    "토션빔 2열 꿀렁임멀미": 1.2,
}

# Category classification mapping for key terms
TERM_CATEGORY_MAP: Dict[str, str] = {
    "지하주차장 입차거부": "Parking / Social",
    "배트맨타이어 웻그립": "Rainy Driving / Tire",
    "움직이는 시한폭탄": "Social Stigma / Safety",
    "혹한기 굼벵이충전": "Charging / LFP",
    "기계식주차 중량초과": "Parking / Dimension",
    "BMS 20% 벽돌방전": "Charging / BMS",
    "빗길 맨홀 피쉬테일": "Rainy Driving / Handling",
    "경사로 오토홀드 롤백": "Hill Climbing / HSA",
    "환경부 PLC 통신튕김": "Charging / Protocol",
    "중고차 감가폭탄": "Economic / Residual Value",
    "3D 어라운드뷰 왜곡": "Parking / Camera",
    "DiPilot 팬텀브레이킹": "Rainy Driving / ADAS",
    "1톤 화물 출력쓰로틀": "Hill Climbing / Commercial",
    "충전건 락 결빙고착": "Charging / Hardware",
    "12V 저전압 배터리방전": "Charging / 12V",
    "바퀴달린 알리익스프레스": "Social Stigma / Quality",
    "조립단차 웨더스트립누수": "Rainy Driving / Body",
    "오토와이퍼 채터링소음": "Rainy Driving / Wiper",
    "N단 중립 이중주차불가": "Parking / Usability",
    "부품수급 AS 3개월": "Maintenance / Logistics",
    "오르막 젖은노면 휠스핀": "Hill Climbing / TCS",
    "초음파센서 고스트비핑": "Parking / Sensors",
    "공조기 습기제거불능": "Rainy Driving / Climate",
    "하부볼트 붉은녹부식": "Durability / Rust",
    "통풍시트 풍량미흡": "Interior / Comfort",
    "저SoC 급경사 출력저하": "Hill Climbing / Battery",
    "UI 한글화 번역오류": "Software / UI",
    "완속충전기 7kW 세션중단": "Charging / Slow",
    "토션빔 2열 꿀렁임멀미": "Ride Comfort / Suspension",
    "블레이드배터리 화재공포": "Safety / Battery",
    # Multi-Brand Additions
    "ICCU 고속도로 셧다운": "Charging / ICCU",
    "파라시스 배터리 화재포비아": "Safety / Battery Fire",
    "옥토밸브 혹한기 히터사망": "Thermal / Octovalve",
    "기가캐스팅 4천만원 전손": "Economic / Gigacasting",
    "타이칸 800V PTC 얼음방": "Climate / PTC Heater",
    "MK C2 제동 부스트상실": "Braking / MK C2",
    "비전 오토와이퍼 오작동": "Rainy Driving / Vision Wiper",
    "리어와이퍼 부재 시야차단": "Rainy Driving / Rear Wiper",
    "완속 3.5kW 디레이팅패치": "Charging / Derating",
    "TCAM 통신두절 키리스먹통": "Connectivity / Telematics",
    "전기차 자차보험료 할증폭탄": "Economic / Insurance",
    "원격주차 센서오판 휠긁힘": "Parking / RSPA Wheel",
    "센트리 뱀파이어 드레인": "Charging / Vampire Drain",
}

_DOMAIN_CAT_TO_REPORT_CAT: Dict[str, str] = {
    "bmw_braking": "Braking / MK C2",
    "bmw_charging": "Charging / CCU",
    "charging_12v": "Charging / 12V",
    "charging_cpo": "Charging / Protocol",
    "charging_lfp": "Charging / LFP",
    "charging_lock": "Charging / Hardware",
    "charging_protocol": "Charging / Protocol",
    "chassis_brake": "Braking / Regenerative",
    "chassis_control": "Hill Climbing / TCS",
    "chassis_suspension": "Ride Comfort / Suspension",
    "commercial_vehicles": "Hill Climbing / Commercial",
    "economics_as": "Economic / Maintenance",
    "general_derogatory": "Social Stigma / Quality",
    "hill_climbing": "Hill Climbing / HSA",
    "hill_climbing_power": "Hill Climbing / Commercial",
    "hyundai_as": "Maintenance / Logistics",
    "hyundai_charging": "Charging / ICCU",
    "hyundai_driving": "Rainy Driving / Visibility",
    "hyundai_parking": "Parking / RSPA",
    "mercedes_battery": "Safety / Battery Fire",
    "mercedes_braking": "Braking / Boost",
    "mercedes_infotainment": "Software / Infotainment",
    "parking": "Parking / Usability",
    "parking_camera": "Parking / Camera",
    "parking_sensors": "Parking / Sensors",
    "parking_social": "Parking / Social",
    "polestar_comfort": "Ride Comfort / Suspension",
    "polestar_connectivity": "Connectivity / Telematics",
    "porsche_climate": "Climate / PTC Heater",
    "rain_driving_adas": "Rainy Driving / ADAS",
    "rain_driving_body": "Rainy Driving / Body",
    "rain_driving_handling": "Rainy Driving / Handling",
    "rain_driving_tires": "Rainy Driving / Tire",
    "safety_general": "Safety / Critical",
    "tech_battery": "Safety / Battery",
    "tech_bms": "Charging / BMS",
    "tech_electrical": "Charging / ICCU",
    "tech_platform": "Platform / E-GMP",
    "tech_thermal": "Thermal / HVAC",
    "tesla_body": "Economic / Gigacasting",
    "tesla_charging": "Charging / Vampire Drain",
    "tesla_driving": "Rainy Driving / Winter",
    "tesla_infotainment": "Software / Infotainment",
    "tesla_parking": "Parking / Wheel",
    "tesla_steering": "Chassis / Steering",
    "tesla_suspension": "Chassis / Suspension",
    "tesla_thermal": "Thermal / Octovalve",
    "tesla_vision": "Parking / Vision",
    "tesla_wiper": "Rainy Driving / Vision Wiper",
}

_CANONICAL_MASTER_TOPICS: List[Tuple[str, str, List[str], float, float]] = [
    ("지하주차장 입차거부", "Parking / Social", ["지하주차장 입차 거부", "지하주차장 입차 금지", "지하주차장 진입 거부", "지하주차장", "입차거부", "입차금지", "시한폭탄"], 8.8, 2.5),
    ("배트맨타이어 웻그립", "Rainy Driving / Tire", ["순정 Atlas Batman OE 타이어", "Atlas Batman A51 타이어", "배트맨타이어", "배트맨 타이어", "Atlas Batman", "웻그립", "빗길 웻그립 (젖은노면 접지력)"], 8.5, 2.5),
    ("움직이는 시한폭탄", "Social Stigma / Safety", ["움직이는 시한폭탄 (화재 포비아)", "움직이는 시한폭탄", "시한폭탄", "화재 테러범", "화재 테러범 취급", "불쇼", "배터리 열폭주 화재 불쇼", "화재포비아", "아파트 지하주차장 화재 포비아"], 9.2, 2.5),
    ("혹한기 굼벵이충전", "Charging / LFP", ["혹한기 LFP 굼벵이 충전", "굼벵이충전", "굼벵이 충전", "저온방전", "반토막충전", "저온 급속 반토막 충전"], 7.9, 2.0),
    ("기계식주차 중량초과", "Parking / Dimension", ["LFP 공차중량 2톤 초과", "기계식 주차타워 입고 불가", "공차중량 2톤 초과", "중량초과", "중량 초과", "기계식주차"], 7.2, 1.5),
    ("BMS 20% 벽돌방전", "Charging / BMS", ["BMS SOC 잔량 오판 및 20%→0% 급락 벽돌 방전", "BMS (배터리관리시스템)", "BMS", "벽돌방전", "벽돌 방전", "벽돌", "차량 시스템 벽돌", "시스템 벽돌 현상", "뻥배터리"], 9.5, 2.5),
    ("빗길 맨홀 피쉬테일", "Rainy Driving / Handling", ["빗길 맨홀/철판 피쉬테일", "피쉬테일", "차체 털림", "차체털림", "빗길 차체 털림", "스핀"], 8.9, 2.5),
    ("경사로 오토홀드 롤백", "Hill Climbing / HSA", ["경사로 정차 후 출발 시 롤백 (뒤로 밀림)", "경사로 오토홀드 롤백 덜컹", "롤백", "롤백 덜컹", "오토홀드", "전자식 오토홀드", "뒤로밀림"], 8.4, 2.2),
    ("환경부 PLC 통신튕김", "Charging / Protocol", ["환경부 급속 충전기 PLC 튕김", "충전 PLC 통신 튕김", "충전 세션 튕김", "환경부 튕김", "환경부", "통신튕김", "세션튕김", "PLC 통신"], 7.8, 2.0),
    ("중고차 감가폭탄", "Economic / Residual Value", ["중고차 잔존가치 감가폭탄", "중고차 감가상각", "감가폭탄", "감가상각", "감가상각 지옥", "반값"], 7.5, 1.8),
    ("3D 어라운드뷰 왜곡", "Parking / Camera", ["3D 어라운드뷰 왜곡", "3D 어라운드뷰", "어라운드뷰", "어안렌즈", "어안렌즈 광각 왜곡", "어안렌즈 굴절 왜곡", "프레임드랍", "카메라 15fps 프레임 드랍"], 6.8, 1.5),
    ("DiPilot 팬텀브레이킹", "Rainy Driving / ADAS", ["폭우 시 ADAS 팬텀 브레이킹", "유령 급제동 (고스트 브레이킹)", "우천 시 유령 급제동", "팬텀브레이킹", "팬텀 브레이킹", "유령급제동", "DiPilot"], 8.7, 2.5),
    ("1톤 화물 출력쓰로틀", "Hill Climbing / Commercial", ["모터 과열 거북이모드 출력 제한", "모터/인버터 발열 쓰로틀링", "1톤 화물 적재 등판 불가", "모터 출력 제한", "급경사 등판 불능", "거북이모드", "열쓰로틀링", "T4K", "알리트럭", "짱트럭", "중국산 1톤 전기 화물차 멸칭"], 8.6, 2.2),
    ("충전건 락 결빙고착", "Charging / Hardware", ["충전 커넥터 락 고착", "충전건 물림 고착", "혹한기 충전구 결빙", "충전 커넥터 솔레노이드 락", "충전건고착", "물림 현상", "충전구 결빙", "솔레노이드락"], 7.4, 1.8),
    ("12V 저전압 배터리방전", "Charging / 12V", ["12V 저전압 배터리 방전", "12V 저전압 배터리", "12V 방전 벽돌차", "12V방전", "12V배터리", "보조배터리", "벽돌차"], 8.2, 2.0),
    ("바퀴달린 알리익스프레스", "Social Stigma / Quality", ["바퀴달린 알리익스프레스", "바퀴달린 알리", "알리직구차", "짱깨차", "중국산 자동차 비하 멸칭", "중국산 차량 축약 멸칭", "테무차"], 8.0, 2.0),
    ("조립단차 웨더스트립누수", "Rainy Driving / Body", ["조립 단차 웨더스트립 빗물 누수", "조립 단차", "도어 고무 웨더스트립 조립 불량", "실내 빗물 누수", "단차누수", "단차", "누수", "웨더스트립"], 6.9, 1.8),
    ("오토와이퍼 채터링소음", "Rainy Driving / Wiper", ["와이퍼 암 채터링 소음", "오토 와이퍼 로직", "와이퍼 채터링 소음", "채터링소음", "채터링", "레인센서"], 5.2, 1.2),
    ("N단 중립 이중주차불가", "Parking / Usability", ["N단 중립 이중주차 불가", "아파트 이중주차 불가", "이중주차불가", "이중주차", "EPB", "EPB 전자식 파킹 브레이크", "전자식파킹"], 6.3, 1.5),
    ("부품수급 AS 3개월", "Maintenance / Logistics", ["AS 부품 수급 3개월 지연", "AS 부품 수급 부족", "선전 직구 자가수리 부품", "어부바 렉카 견인", "부품수급", "부품 수급", "선전직구부품", "어부바 견인"], 7.9, 1.8),
    ("오르막 젖은노면 휠스핀", "Hill Climbing / TCS", ["젖은 노면/오르막 휠스핀", "빗길 고속 수막현상", "휠스핀", "수막현상", "TCS", "TCS (트랙션컨트롤)", "토크벡터링"], 7.6, 2.0),
    ("초음파센서 고스트비핑", "Parking / Sensors", ["초음파 센서 허위 고스트 비핑", "초음파 주차 센서 (USS)", "고스트비핑", "고스트 비핑", "초음파센서", "후방센서"], 5.4, 1.2),
    ("공조기 습기제거불능", "Rainy Driving / Climate", ["공조기 디프로스트 성에/습기 제거", "디프로스트", "성에제거", "김서림제거", "공조기결로"], 7.3, 1.5),
    ("하부볼트 붉은녹부식", "Durability / Rust", ["하부 섀시 볼트 붉은 녹 부식", "하부부식", "서브프레임부식", "방청코팅", "볼트부식"], 7.1, 1.5),
    ("통풍시트 풍량미흡", "Interior / Comfort", ["통풍시트", "통풍시트 풍량미흡", "실내마감", "플라스틱잡소리", "내장재"], 4.5, 1.2),
    ("저SoC 급경사 출력저하", "Hill Climbing / Battery", ["저SoC 배터리 전압 강하 급경사 출력 저하", "전압 강하 (Voltage Sag)", "전압강하", "Voltage Sag", "출력저하", "출력제한"], 8.1, 2.0),
    ("UI 한글화 번역오류", "Software / UI", ["계기판 한글화 번역 오류", "UI 번역", "오타", "폰트깨짐", "인포테인먼트"], 4.8, 1.2),
    ("완속충전기 7kW 세션중단", "Charging / Slow", ["7kW 완속 충전 세션 중단", "완속충전", "7kW완속", "세션중단", "에버온"], 6.7, 1.5),
    ("토션빔 2열 꿀렁임멀미", "Ride Comfort / Suspension", ["후륜 토션빔 서스펜션 꿀렁임", "후륜 토션빔 서스펜션", "토션빔", "2열 승차감", "방지턱멀미", "하체셋업"], 5.8, 1.2),
    ("블레이드배터리 화재공포", "Safety / Battery", ["블레이드 배터리 화재 공포", "블레이드 배터리", "블레이드배터리", "LFP 배터리", "리튬인산철", "열폭주", "자폭차"], 9.0, 2.5),
]


def _sync_canonical_maps() -> None:
    """Ensure canonical_name stems from DomainTokenizer map to consistent weights and categories."""
    for _topic_name, cat, aliases, _dsi, weight in _CANONICAL_MASTER_TOPICS:
        DOMAIN_SEVERITY_MAP.setdefault(_topic_name, weight)
        TERM_CATEGORY_MAP.setdefault(_topic_name, cat)
        for alias in aliases:
            DOMAIN_SEVERITY_MAP.setdefault(alias, weight)
            TERM_CATEGORY_MAP.setdefault(alias, cat)

    for term, dom_cat, sev_weight, canon in BASE_AUTOMOTIVE_LEXICON:
        if dom_cat.startswith("vehicle_") or not canon:
            continue
        resolved_weight = DOMAIN_SEVERITY_MAP.get(
            canon,
            DOMAIN_SEVERITY_MAP.get(term, min(2.5, max(1.0, float(sev_weight)))),
        )
        DOMAIN_SEVERITY_MAP.setdefault(canon, resolved_weight)
        DOMAIN_SEVERITY_MAP.setdefault(term, resolved_weight)
        resolved_cat = TERM_CATEGORY_MAP.get(
            canon,
            TERM_CATEGORY_MAP.get(term, _DOMAIN_CAT_TO_REPORT_CAT.get(dom_cat, "General Defect")),
        )
        TERM_CATEGORY_MAP.setdefault(canon, resolved_cat)
        TERM_CATEGORY_MAP.setdefault(term, resolved_cat)


_sync_canonical_maps()


class StatisticalRanker:
    """
    Statistical NLP Analysis and Keyword Ranking Engine.
    Processes tokenized complaint records to extract TF, DF, Smooth TF-IDF, N-grams, and Composite Complaint Scores.
    """

    def __init__(
        self,
        records: Optional[List[Dict[str, Any]]] = None,
        tokenizer: Optional[DomainTokenizer] = None,
        sentiment_engine: Optional[SentimentEngine] = None
    ):
        self.records = list(records) if isinstance(records, (list, tuple)) else []
        self.num_docs = len(self.records)
        self.tokenizer = tokenizer or DomainTokenizer()
        self.sentiment_engine = sentiment_engine or SentimentEngine(self.tokenizer)

        # Corpus Frequency Counters
        self.doc_freq: Counter = Counter()
        self.term_freq: Counter = Counter()
        self.tokenized_docs: List[List[str]] = []
        self.doc_dsi_scores: List[float] = []
        self.doc_sentiments: List[Any] = []
        self._fitted_records: List[Dict[str, Any]] = []
        self.term_sample_quotes: Dict[str, List[str]] = defaultdict(list)
        self.term_dsi_values: Dict[str, List[float]] = defaultdict(list)

        if self.records:
            self.fit_and_process()

    def fit_and_process(self, records: Optional[List[Dict[str, Any]]] = None):
        """Tokenize documents, populate frequency matrices, and calculate document-level DSI."""
        if records is not None:
            self.records = list(records) if isinstance(records, (list, tuple)) else []

        self.doc_freq.clear()
        self.term_freq.clear()
        self.tokenized_docs.clear()
        self.doc_dsi_scores.clear()
        self.doc_sentiments.clear()
        self._fitted_records.clear()
        self.term_sample_quotes.clear()
        self.term_dsi_values.clear()

        seen_quotes_by_stem: Dict[str, Set[str]] = defaultdict(set)
        valid_doc_count = 0

        for rec in self.records:
            if not isinstance(rec, dict):
                continue
            valid_doc_count += 1
            self._fitted_records.append(rec)
            raw_t = rec.get("post_title")
            raw_q = rec.get("raw_quote")
            raw_top = rec.get("defect_topic")
            title = str(raw_t) if raw_t is not None else ""
            quote = str(raw_q) if raw_q is not None else ""
            topic = str(raw_top) if raw_top is not None else ""
            full_text = f"{title} {topic} {quote}"

            # Tokenize once and reuse tokens in SentimentEngine
            tokens = self.tokenizer.tokenize(full_text)
            sent_res = self.sentiment_engine.classify(full_text, tokens=tokens)
            raw_dsi = getattr(sent_res, "dsi_score", 0.0)
            if isinstance(raw_dsi, bool) or not isinstance(raw_dsi, (int, float)) or not math.isfinite(raw_dsi):
                dsi = 0.0
            else:
                dsi = max(0.0, min(10.0, 0.0 if raw_dsi == 0.0 else float(raw_dsi)))
            self.doc_sentiments.append(sent_res)
            self.doc_dsi_scores.append(dsi)
            doc_stems: List[str] = []

            for tok in (tokens or []):
                if not isinstance(tok, dict):
                    continue
                stem = str(tok.get("stem") or "").strip()
                if len(stem) < 2 or stem in KOREAN_STOPWORDS:
                    continue
                doc_stems.append(stem)
                self.term_freq[stem] += 1
                self.term_dsi_values[stem].append(dsi)
                if quote and quote not in seen_quotes_by_stem[stem]:
                    seen_quotes_by_stem[stem].add(quote)
                    self.term_sample_quotes[stem].append(quote)

            self.tokenized_docs.append(doc_stems)

            # Update Document Frequency (DF)
            for unique_stem in set(doc_stems):
                self.doc_freq[unique_stem] += 1

        self.num_docs = valid_doc_count

    def compute_tfidf(self, term: str) -> float:
        """
        Calculate Smooth Corpus-level TF-IDF:
        TF-IDF(t) = TF(t) * (ln((1 + N) / (1 + DF(t))) + 1.0)
        """
        if not isinstance(term, str) or not term:
            return 0.0
        tf = self.term_freq.get(term, 0)
        df = self.doc_freq.get(term, 0)
        if tf == 0 or df == 0 or self.num_docs == 0:
            return 0.0
        smooth_idf = math.log((1.0 + self.num_docs) / (1.0 + df)) + 1.0
        return round(tf * smooth_idf, 2)

    def extract_ngrams(
        self,
        n: int = 2,
        min_freq: int = 3,
        top_k: int = 20
    ) -> List[Tuple[Tuple[str, ...], int, float]]:
        """
        Extract N-grams and score with Pointwise Mutual Information (PMI).
        Returns: List of ((w1, w2, ...), count, pmi_score)
        """
        if (
            not isinstance(n, int)
            or isinstance(n, bool)
            or n < 1
            or not isinstance(top_k, int)
            or isinstance(top_k, bool)
            or top_k <= 0
        ):
            return []
        if not isinstance(min_freq, int) or isinstance(min_freq, bool) or min_freq < 1:
            min_freq = max(1, min_freq) if isinstance(min_freq, int) and not isinstance(min_freq, bool) else 3
        ngram_counts: Counter = Counter()
        total_ngrams = 0

        for doc_stems in self.tokenized_docs:
            for i in range(len(doc_stems) - n + 1):
                gram = tuple(doc_stems[i:i + n])
                # Skip if contains common stopwords
                if any(w in KOREAN_STOPWORDS for w in gram):
                    continue
                ngram_counts[gram] += 1
                total_ngrams += 1

        total_tokens = sum(self.term_freq.values()) or 1
        scored_ngrams = []

        for gram, count in ngram_counts.items():
            if count < min_freq:
                continue

            p_joint = count / (total_ngrams or 1)
            if p_joint > 0.0:
                log_p_indep = sum(math.log2(max(1, self.term_freq.get(w, 1)) / total_tokens) for w in gram)
                pmi = math.log2(p_joint) - log_p_indep
                if not math.isfinite(pmi):
                    pmi = 0.0
            else:
                pmi = 0.0
            pmi_rounded = round(pmi, 2)
            if pmi_rounded == 0.0:
                pmi_rounded = 0.0
            scored_ngrams.append((gram, count, pmi_rounded))

        scored_ngrams.sort(key=lambda x: (x[1], x[2]), reverse=True)
        return scored_ngrams[:top_k]

    def compute_top_keywords(
        self,
        records: Optional[List[Dict[str, Any]]] = None,
        top_n: int = 30
    ) -> List[Dict[str, Any]]:
        """
        Compute authoritative TOP 30 Complaint Keywords ranking using Composite Complaint Score (CCS).
        CCS(t) = TF(t)^0.85 * Smooth_IDF(t) * W_domain(t)
        """
        if records is not None:
            self.fit_and_process(records)
        if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0:
            return []

        # Authoritative master topics for the top ranking table matching project inventory
        canonical_master_topics = _CANONICAL_MASTER_TOPICS

        # Calculate actual corpus metrics across all canonical topics before slicing top_n
        raw_total_tokens = sum(self.term_freq.values())
        total_tokens = raw_total_tokens or 1

        topic_entries: List[Dict[str, Any]] = []
        unmatched_entries: List[Tuple[Dict[str, Any], Tuple[str, ...]]] = []

        for topic_name, cat, alias_terms, default_dsi, domain_weight in canonical_master_topics:
            raw_count = 0
            matching_dsi_vals: List[float] = []
            quotes_pool: List[str] = []
            seen_aliases: Set[str] = set()

            for alias in alias_terms:
                if alias in seen_aliases:
                    continue
                seen_aliases.add(alias)
                raw_count += self.term_freq.get(alias, 0)
                matching_dsi_vals.extend(self.term_dsi_values.get(alias, []))
                quotes_pool.extend(self.term_sample_quotes.get(alias, []))

            entry: Dict[str, Any] = {
                "topic_name": topic_name,
                "cat": cat,
                "default_dsi": default_dsi,
                "domain_weight": domain_weight,
                "raw_count": raw_count,
                "matching_dsi_vals": matching_dsi_vals,
                "quotes_pool": quotes_pool,
            }
            topic_entries.append(entry)
            if raw_count == 0:
                unmatched_entries.append((entry, tuple(alias_terms)))

        # Single O(N) fallback scan across all unmatched topics instead of up to 30*N scans
        if unmatched_entries and self.records:
            for rec in self.records:
                if not isinstance(rec, dict):
                    continue
                q_str = str(rec.get("raw_quote") or "")
                t_str = str(rec.get("defect_topic") or "")
                txt = f"{q_str} {t_str}"
                for entry, aliases in unmatched_entries:
                    if any(a in txt for a in aliases):
                        entry["raw_count"] += 1
                        if q_str:
                            entry["quotes_pool"].append(q_str)

        ranked_results: List[Dict[str, Any]] = []
        for entry in topic_entries:
            topic_name = entry["topic_name"]
            cat = entry["cat"]
            default_dsi = entry["default_dsi"]
            domain_weight = entry["domain_weight"]
            raw_count = entry["raw_count"]
            matching_dsi_vals = entry["matching_dsi_vals"]
            quotes_pool = entry["quotes_pool"]

            if raw_count == 0:
                share_pct = 0.0
                tfidf = 0.0
                mean_dsi = 0.0
                ccs_score = 0.0
            else:
                share_pct = 0.0 if raw_total_tokens == 0 else min(100.0, round((raw_count / total_tokens) * 100, 2))
                raw_df = max(1, len(set(quotes_pool)) or int(raw_count * 0.75))
                if self.num_docs > 0:
                    df = min(self.num_docs, raw_df)
                    smooth_idf = max(1.0, math.log((1.0 + self.num_docs) / (1.0 + df)) + 1.0)
                else:
                    smooth_idf = 1.0
                tfidf = round(raw_count * smooth_idf, 2)

                if matching_dsi_vals:
                    mean_dsi = max(0.0, min(10.0, round(sum(matching_dsi_vals) / len(matching_dsi_vals), 1) + 0.0))
                else:
                    mean_dsi = max(0.0, min(10.0, default_dsi))

                ccs_score = round((raw_count ** 0.85) * smooth_idf * domain_weight, 2) + 0.0

            # Representative Quote
            best_quote = quotes_pool[0] if quotes_pool else f"{topic_name} 관련 실사용자 불만 코멘트"
            # Format snippet
            clean_snippet = _WHITESPACE_RE.sub(' ', best_quote).strip()
            if len(clean_snippet) > 85:
                clean_snippet = clean_snippet[:82] + "..."

            ranked_results.append({
                "rank": 0,
                "keyword": topic_name,
                "category": cat,
                "raw_count": raw_count,
                "share_pct": share_pct,
                "tfidf": tfidf,
                "mean_dsi": mean_dsi,
                "ccs_score": ccs_score,
                "representative_quote": clean_snippet,
                "_default_dsi": default_dsi,
            })

        ranked_results.sort(
            key=lambda row: (row["ccs_score"], row["raw_count"], row["_default_dsi"]),
            reverse=True,
        )
        final_results: List[Dict[str, Any]] = []
        for idx, row in enumerate(ranked_results[:top_n], 1):
            row.pop("_default_dsi", None)
            row["rank"] = idx
            final_results.append(row)

        return final_results

    _BRAND_TEXT_MATCHERS: Dict[str, Tuple[Tuple[str, ...], Optional[re.Pattern[str]]]] = {
        "tesla": (("tesla", "테슬라", "model 3", "model y", "model s", "model x", "하이랜드", "주니퍼", "사이버트럭", "cybertruck", "위버터빈"), None),
        "hyundai_kia": (("hyundai", "kia", "ioniq", "아이오닉", "현대", "기아", "코나", "kona", "니로", "niro", "포터", "porter", "봉고", "bongo", "iccu", "egmp", "e-gmp"), re.compile(r"\b(?:ev3|ev6|ev9)\b")),
        "genesis": (("genesis", "제네시스", "gv60", "eg80", "egv70", "electrified g80", "electrified gv70"), None),
        "mercedes": (("mercedes", "benz", "벤츠", "메르세데스", "파라시스"), re.compile(r"\b(?:eqa|eqb|eqe|eqs)\b")),
        "bmw": (("bmw", "mk c2"), re.compile(r"\b(?:i4|i5|i7|ix1|ix3|ix)\b")),
        "porsche": (("taycan", "타이칸", "porsche", "포르쉐"), None),
        "polestar": (("polestar", "폴스타", "tcam", "티캠"), None),
        "gm": (("chevrolet", "쉐보레", "equinox", "이쿼녹스", "볼트ev", "볼트 ev", "볼트euv", "볼트 euv", "chevrolet bolt", "bolt ev", "bolt euv", "얼티엄", "ultium"), re.compile(r"\b(?:bolt|gm)\b")),
        "byd": (
            ("비와이디", "비야디", "아토", "돌핀", "sealion", "씰리온", "씨라이언", "동풍소콘", "마사다", "이티밴", "et-van", "etvan", "제이스모빌리티", "짱차", "짱깨차"),
            re.compile(r"(?<!weather\s)(?<!water\s)\b(?:byd|seal|atto\d*|t4k|dfsk|masada|dolphin)\b"),
        ),
    }

    _BRAND_ALIAS_MAP: Dict[str, str] = {
        "tesla": "tesla", "테슬라": "tesla",
        "hyundai_kia": "hyundai_kia", "현대기아": "hyundai_kia", "hyundai": "hyundai_kia",
        "kia": "hyundai_kia", "현대": "hyundai_kia", "기아": "hyundai_kia",
        "genesis": "genesis", "제네시스": "genesis",
        "mercedes": "mercedes", "benz": "mercedes", "벤츠": "mercedes", "메르세데스": "mercedes",
        "bmw": "bmw",
        "porsche": "porsche", "포르쉐": "porsche",
        "polestar": "polestar", "폴스타": "polestar",
        "gm": "gm", "chevrolet": "gm", "쉐보레": "gm",
        "byd": "byd", "chinese": "byd", "중국산": "byd", "dfsk": "byd", "et-van": "byd",
    }

    @classmethod
    def _matches_brand_text(cls, text: str, canonical_brand: str) -> bool:
        if not text:
            return False
        matcher = cls._BRAND_TEXT_MATCHERS.get(canonical_brand)
        if matcher is None:
            return False
        substrings, word_re = matcher
        if any(k in text for k in substrings):
            return True
        return bool(word_re is not None and word_re.search(text))

    @classmethod
    def _detect_any_brand_in_text(cls, text: str) -> Optional[str]:
        if not text:
            return None
        for bkey in cls._BRAND_TEXT_MATCHERS:
            if cls._matches_brand_text(text, bkey):
                return bkey
        return None

    def compute_brand_top_keywords(
        self,
        records: Optional[List[Dict[str, Any]]] = None,
        brand: str = "tesla",
        top_n: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Compute top complaint keywords filtered for a specific automotive brand family.
        Supported brands: 'tesla', 'hyundai_kia', 'genesis', 'mercedes', 'bmw', 'porsche', 'polestar', 'gm', 'chevrolet', 'byd', 'chinese'
        """
        if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0:
            return []
        raw_recs = records if records is not None else self.records
        recs = [r for r in raw_recs if isinstance(r, dict)] if isinstance(raw_recs, (list, tuple)) else []
        brand_lower = str(brand or "").strip().lower()
        if not brand_lower:
            return []
        canonical_brand = self._BRAND_ALIAS_MAP.get(brand_lower)

        filtered_recs = []
        for r in recs:
            v = str(r.get("target_vehicle") or "").lower()
            q = str(r.get("raw_quote") or "").lower()
            t = str(r.get("post_title") or "").lower()

            if canonical_brand is not None:
                veh_brand = self._detect_any_brand_in_text(v)
                if veh_brand is not None:
                    if veh_brand == canonical_brand:
                        filtered_recs.append(r)
                elif self._matches_brand_text(f"{t} {q}", canonical_brand):
                    filtered_recs.append(r)
            else:
                if v:
                    if brand_lower in v:
                        filtered_recs.append(r)
                elif brand_lower in f"{t} {q}":
                    filtered_recs.append(r)

        if not filtered_recs:
            return []

        can_slice_precomputed = (
            (records is None or (len(recs) == len(self._fitted_records) and all(a is b for a, b in zip(recs, self._fitted_records))))
            and len(self.tokenized_docs) == len(self._fitted_records)
            and len(self.doc_dsi_scores) == len(self._fitted_records)
        )

        if can_slice_precomputed:
            idx_by_rec_id = {id(rec): idx for idx, rec in enumerate(self._fitted_records)}
            sub_term_freq: Counter = Counter()
            sub_doc_freq: Counter = Counter()
            sub_term_dsi_values: Dict[str, List[float]] = defaultdict(list)
            sub_term_sample_quotes: Dict[str, List[str]] = defaultdict(list)
            sub_seen_quotes: Dict[str, Set[str]] = defaultdict(set)
            sub_num_docs = 0

            for rec in filtered_recs:
                doc_idx = idx_by_rec_id.get(id(rec))
                if doc_idx is None:
                    can_slice_precomputed = False
                    break
                sub_num_docs += 1
                doc_stems = self.tokenized_docs[doc_idx]
                dsi = self.doc_dsi_scores[doc_idx]
                raw_q = rec.get("raw_quote")
                quote = str(raw_q) if raw_q is not None else ""
                for stem in doc_stems:
                    sub_term_freq[stem] += 1
                    sub_term_dsi_values[stem].append(dsi)
                    if quote and quote not in sub_seen_quotes[stem]:
                        sub_seen_quotes[stem].add(quote)
                        sub_term_sample_quotes[stem].append(quote)
                for unique_stem in set(doc_stems):
                    sub_doc_freq[unique_stem] += 1

        if not can_slice_precomputed:
            sub_ranker = StatisticalRanker(filtered_recs, self.tokenizer, self.sentiment_engine)
            sub_term_freq = sub_ranker.term_freq
            sub_doc_freq = sub_ranker.doc_freq
            sub_num_docs = sub_ranker.num_docs
            sub_term_dsi_values = sub_ranker.term_dsi_values
            sub_term_sample_quotes = sub_ranker.term_sample_quotes

        scored_terms = []
        total_tokens = sum(sub_term_freq.values()) or 1

        for term, count in sub_term_freq.items():
            if term in KOREAN_STOPWORDS or len(term) < 2:
                continue
            df = min(sub_num_docs, sub_doc_freq.get(term, 1)) if sub_num_docs > 0 else 1
            smooth_idf = max(1.0, math.log((1.0 + sub_num_docs) / (1.0 + df)) + 1.0) if sub_num_docs > 0 else 1.0
            weight = DOMAIN_SEVERITY_MAP.get(term, 1.2)
            ccs = (count ** 0.85) * smooth_idf * weight
            dsi_vals = sub_term_dsi_values.get(term, [7.0])
            mean_dsi = max(0.0, min(10.0, round(sum(dsi_vals) / len(dsi_vals), 1) + 0.0)) if dsi_vals else 7.0
            category = TERM_CATEGORY_MAP.get(term, "General Defect")
            quotes = sub_term_sample_quotes.get(term, [])
            sample_q = _WHITESPACE_RE.sub(' ', quotes[0]).strip() if quotes else f"{term} 관련 결함 이슈"
            if len(sample_q) > 85:
                sample_q = sample_q[:82] + "..."

            scored_terms.append({
                "keyword": term,
                "category": category,
                "raw_count": count,
                "share_pct": round((count / total_tokens) * 100, 2),
                "tfidf": round(count * smooth_idf, 2),
                "mean_dsi": mean_dsi,
                "ccs_score": round(ccs, 2) + 0.0,
                "representative_quote": sample_q,
            })

        scored_terms.sort(key=lambda x: (x["ccs_score"], x["raw_count"]), reverse=True)
        for idx, row in enumerate(scored_terms[:top_n], 1):
            row["rank"] = idx

        return scored_terms[:top_n]


def main():
    """CLI test harness for statistical ranker."""
    data_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "compiled_complaints.json")
    with open(data_path, "r", encoding="utf-8-sig") as f:
        records = json.load(f, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"Invalid JSON constant: {c}")))

    ranker = StatisticalRanker(records)
    top30 = ranker.compute_top_keywords(records, top_n=30)
    ngrams = ranker.extract_ngrams(n=2, min_freq=2, top_k=10)

    print("=" * 80)
    print("STATISTICAL COMPLAINT KEYWORDS RANKING (TOP 10 OF 30)")
    print("=" * 80)
    print(f"{'Rank':<5} | {'Keyword':<24} | {'Category':<24} | {'TF':<5} | {'Share%':<6} | {'TF-IDF':<8} | {'DSI':<5}")
    print("-" * 80)
    for row in top30[:10]:
        print(f"{row['rank']:<5} | {row['keyword']:<24} | {row['category']:<24} | {row['raw_count']:<5} | {row['share_pct']:<6.2f} | {row['tfidf']:<8.2f} | {row['mean_dsi']:<5.1f}")
    print("=" * 80)
    print("TOP BI-GRAM COLLOCATIONS (PMI):")
    for gram, cnt, pmi in ngrams[:5]:
        print(f"  - {' + '.join(gram):<35} (Freq: {cnt}, PMI: {pmi})")
    print("=" * 80)


if __name__ == "__main__":
    main()
