"""Contextual Defect Classification Engine for Korean EV Community Data.

Implements the multi-stage filter and scoring pipelines:
- Stage 1: Noise & Exclusion Filter (Journalistic, Stock spam, Pure flame wars via SpamFilter)
- Stage 2: Ownership Anchor & Operational Symptom Verification
- Stage 3: Negation, Concessive Scoping, and Sarcasm Resolution
- Stage 4: Defect Actionability Gate & 5-Pillar Taxonomy Classification

Scoring engines:
- Sentiment Polarity P in [-1.0, 1.0]
- Normalized Defect Negativity N_score in [0.0, 1.0]
- 5-Dimensional Defect Severity Index (DSI) in [0.0, 10.0]

Authoritative reference:
- /Users/a7890/src/my-e-car/.agents/spec_miner_nlp_workflow/specifications.md § 2.2 - § 2.4
- /Users/a7890/src/my-e-car/.agents/orchestrator_daily_monitor/PROJECT.md § Interface Contracts
"""

from __future__ import annotations

from bisect import bisect_right
import math
import re
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple, Union
import unicodedata

from filters.slang_lexicon import (
    CONCESSIVES,
    DIMINISHERS,
    LAUGHING_MARKERS,
    NEGATORS,
    OWNERSHIP_ANCHORS,
    RAW_SLANG_ENTRIES,
    SARCASM_PRAISE_WORDS,
    SLANG_CATALOG,
    STANDARD_INTENSIFIERS,
    SUPER_INTENSIFIERS,
    SYMPTOM_PREDICATES,
    SlangEntry,
    _RE_BOUNDED_ICCU,
    _RE_BOUNDED_V2L,
    _RE_BYD_SEAL,
    _RE_DEFECT_GOJANG,
    _RE_DEFECT_IEUM,
    _RE_JEONSON,
    _RE_MEGI,
    _RE_RICE_COOKER_APP,
    _RE_TCAM_KO,
    _RE_WATER_LEAK,
    _decode_bytes_safely,
    find_matching_slang,
    matches_slang_entry,
)
from filters.spam_filter import (
    CATEGORY_KEYWORD_MAP,
    SpamFilter,
    _RE_DEFECT_HAJA,
    evaluate_stage1_noise,
    matches_category_keyword,
)
from filters.vehicle_matcher import extract_vehicle_info
from models.complaint import (
    CANONICAL_CATEGORIES,
    DEFECT_CATEGORY_KO_MAP,
    ComplaintRecord,
    DSIBreakdown,
    RawPost,
    parse_date_str,
)

# High-precision compound defect phrases mapping to canonical taxonomy
COMPOUND_DEFECT_RULES: Dict[str, List[str]] = {
    "BATTERY_CHARGING": [
        "iccu 폭탄", "iccu 터짐", "iccu 고장", "iccu 리콜", "iccu 교체", "iccu 경고등", "iccu",
        "통합충전제어장치", "통합 충전 제어 장치", "통합충전제어기", "통합 충전 제어기",
        "배터리 화재", "배터리 열폭주", "열폭주", "배터리 폭발", "배터리 발화", "배터리 불",
        "배터리 연기", "화재 발생", "불쇼",
        "bms 오작동", "bms 오류", "bms 에러", "bms 경고등", "bms 벽돌", "bms 업데이트",
        "배터리 관리 시스템", "배터리관리시스템", "bms",
        "12v 방전", "12v 배터리 방전", "완속 충전 불량", "급속 충전 중단", "완속 충전 불가",
        "급속 충전 불가", "충전구 안 열림", "v2l 오류", "전원공급장치 점검", "전원공급장치",
        "충전 튕김", "충전 끊김", "절연 저항", "절연 파괴", "냉각수 누수"
    ],
    "DRIVING_POWERTRAIN": [
        # Brake / Deceleration failures (Must override generic '먹통' from software!)
        "브레이크 먹통", "제동 불능", "제동 불가", "스펀지 브레이크", "벽돌 페달",
        "브레이크 밀림", "브레이크 꺼짐", "브레이크 작동안함", "브레이크 안 밟힘", "브레이크 고장",
        "페달 먹통", "회생제동 먹통", "회생제동 불능", "회생제동 풀림", "회생제동 털림",
        "오토홀드 먹통", "오토홀드 오류", "오토홀드 고장", "오토홀드 풀림", "오토홀드 미작동",
        "가속 페달 먹통", "가속 페달 이상", "가속 먹통",
        # Motor / Reducer noise & vibration (Must override generic '소음'/'잡소리' from build quality!)
        "모터 감속기 소음", "감속기 소음", "모터 소음", "감속기 잡소리", "감속기 이음",
        "감속기 쇠소리", "감속기 갈리는", "모터 고주파", "인버터 고주파", "모터 잡소리",
        "모터 진동", "감속기 진동", "모터 감속기", "고래소리", "귀신소리", "구동 모터",
        "감속기 오일", "인버터 소음",
        # Steering & Fishtailing
        "피시테일", "피시테일링", "피쉬테일", "피쉬테일링", "fishtail", "fishtailing",
        "조향 장치 이상", "조향 불능", "조향 먹통", "조향 이상", "조향각",
        "핸들 잠김", "핸들 쏠림", "핸들 털림", "핸들 조향", "mdps 결함", "mdps 이상", "오토스티어 풀림",
        # Powertrain sudden failures
        "동력 상실", "동력상실", "구동력 상실", "급발진", "롤백", "출력 저하",
        "원페달 먹통", "아이페달 풀림", "원페달 풀림"
    ],
    "BUILD_QUALITY": [
        # Electronic door catch failures (Must override generic '먹통' from software!)
        "전자식 도어캐치", "도어캐치", "도어 캐치", "도어캐치 먹통", "도어캐치 실종",
        "외캐치", "오토플러시", "플러시 핸들", "플러시 도어", "팝업 도어", "팝업 핸들",
        "손잡이 먹통", "도어 손잡이 안 나옴", "동결 고착",
        # Body / Cabin defects
        "단차", "누수", "워터파크", "풍절음", "도장 불량", "유리 단차",
        "트렁크 단차", "도어 단차", "찌걱찌걱", "시트 삐걱"
    ],
    "SOFTWARE_ELECTRONICS": [
        # Infotainment & OTA Blackouts
        "ota 블랙아웃", "계기판 블랙아웃", "화면 블랙아웃", "클러스터 블랙아웃",
        "화면 꺼짐", "디스플레이 먹통", "내비 먹통", "네비 먹통", "클러스터 먹통",
        "ota 벽돌", "업데이트 벽돌", "티캠 먹통", "tcam 먹통", "티캠", "tcam",
        "헤드업 디스플레이 먹통", "hud 먹통", "어라운드뷰 왜곡",
        "블랙아웃", "dsm 블랙아웃", "dsm 먹통", "디지털 사이드미러 먹통"
    ],
    "SERVICE_REPAIR_COST": [
        "수리비 폭탄", "전손 처리", "전손", "통교체", "감가상각", "보험료 할증",
        "서비스센터 입고 지연", "부품 수급 지연", "대차 거부", "대차 불가", "하이테크 입고"
    ]
}

# General positive sentiment tokens for praise detection
POSITIVE_LEXICON: Dict[str, float] = {
    "양품": 0.85,
    "만족": 0.80,
    "대만족": 0.95,
    "최고": 0.90,
    "좋다": 0.70,
    "좋네": 0.70,
    "좋음": 0.75,
    "좋습니다": 0.75,
    "좋네요": 0.70,
    "좋아요": 0.70,
    "좋은": 0.65,
    "신세계": 0.90,
    "조용": 0.60,
    "조용하고": 0.60,
    "부드럽": 0.65,
    "편하": 0.65,
    "편리": 0.75,
    "쾌적": 0.80,
    "꿀기능": 0.80,
    "개꿀": 0.80,
    "추천": 0.75,
    "강추": 0.90,
    "극찬": 0.90,
    "훌륭": 0.85,
    "완벽": 0.90,
    "이쁘": 0.60,
    "예쁘": 0.60,
    "이쁨": 0.60,
}

# General negative sentiment tokens beyond slang
NEGATIVE_LEXICON: Dict[str, float] = {
    "고장": -0.80,
    "결함": -0.85,
    "불량": -0.80,
    "위험": -0.85,
    "사고": -0.90,
    "불안": -0.75,
    "짜증": -0.70,
    "열받": -0.80,
    "빡침": -0.85,
    "답답": -0.65,
    "스트레스": -0.75,
    "후회": -0.80,
    "실망": -0.75,
    "최악": -0.95,
    "문제": -0.60,
    "하자": -0.75,
    "식겁": -0.85,
    "죽는 줄": -0.95,
    "죽을 뻔": -0.98,
    "심함": -0.75,
    "심각": -0.85,
    "개판": -0.85,
    "개뿔": -0.70,
    "소음": -0.80,
    "이음": -0.80,
    "떨림": -0.80,
    "흔들림": -0.80,
    "진동": -0.80,
    "경고등": -0.80,
    "오작동": -0.80,
    "방전": -0.85,
    "에러": -0.75,
    "버그": -0.70,
    "블랙아웃": -0.85,
    "멈춤": -0.85,
    "불통": -0.75,
    "튕김": -0.75,
    "꺼짐": -0.80,
}

# Pre-compiled regular expressions for tokenization, boundary matching and ReDoS avoidance
RE_CLAUSE_SPLIT: re.Pattern[str] = re.compile(r"[,;.\n!！]+")
_RE_CLAUSE_SPLIT_CAPTURE: re.Pattern[str] = re.compile(r"([,;.\n!！]+)")
RE_TOKENS: re.Pattern[str] = re.compile(r"[aA]/[sS]|[\w가-힣]+")
RE_HANGUL: re.Pattern[str] = re.compile(r"[가-힣]")
RE_AS_KEYWORD: re.Pattern[str] = re.compile(r"(?<![a-zA-Z0-9])(?:as|a/s)(?![a-zA-Z0-9])", re.IGNORECASE)
_RE_ATTACHED_EOPDA: re.Pattern[str] = re.compile(
    r"없(?:습니다|네요|어요|었음|었어|었던|었습|었다|었고|었네|었지|었죠|었나|었군|더라|는지|는데|지만|군요|이|는|다|고|음|네|어|죠|지)"
)
_RE_GAE_INTENSIFIER: re.Pattern[str] = re.compile(
    r"(?<![가-힣0-9a-zA-Z])개(?!(?:선|인|발|정|시|업|통|최|편|방|념|요|괄|혁|수|월|별|체|입|관|막|장|축|량|조|척|학|화|회|국|근|녕|로|에서|부터|까지|랑|와|과|의|에|도|는|은|를|이|가|\s*$))"
    r"|(?<![가-힣0-9a-zA-Z])개(?=\s|$)"
)
_BOUNDED_COMPOUND_REGEXES: Dict[str, re.Pattern[str]] = {
    "iccu": _RE_BOUNDED_ICCU,
    "bms": re.compile(r"(?<![a-zA-Z0-9])bms(?![a-zA-Z])", re.IGNORECASE),
    "tcam": re.compile(r"(?<![a-zA-Z0-9])tcam(?![a-zA-Z])", re.IGNORECASE),
    "ccnc": re.compile(r"(?<![a-zA-Z0-9])ccnc(?![a-zA-Z0-9])", re.IGNORECASE),
    "ccic": re.compile(r"(?<![a-zA-Z0-9])ccic(?![a-zA-Z0-9])", re.IGNORECASE),
    "avnt": re.compile(r"(?<![a-zA-Z0-9])avnt(?![a-zA-Z0-9])", re.IGNORECASE),
    "dsm": re.compile(r"(?<![a-zA-Z0-9])dsm(?![a-zA-Z0-9])", re.IGNORECASE),
}


def _find_compound_match_spans(phrase: str, text_lower: str) -> List[Tuple[int, int]]:
    """Return all (start, end) match spans for a compound defect phrase in lowercased text."""
    if phrase == "티캠":
        return [m.span() for m in _RE_TCAM_KO.finditer(text_lower)]
    if phrase == "전손":
        return [m.span() for m in _RE_JEONSON.finditer(text_lower)]
    bounded = _BOUNDED_COMPOUND_REGEXES.get(phrase)
    if bounded is not None:
        return [m.span() for m in bounded.finditer(text_lower)]
    spans: List[Tuple[int, int]] = []
    plen = len(phrase)
    if plen == 0:
        return spans
    start = 0
    while True:
        idx = text_lower.find(phrase, start)
        if idx == -1:
            break
        spans.append((idx, idx + plen))
        start = idx + plen
    return spans


def _record_fresh_compound_spans(
    spans: List[Tuple[int, int]],
    covered_starts: List[int],
    covered_ends: List[int],
) -> bool:
    """Record non-subsumed spans in a sorted Pareto frontier and return True if any are fresh."""
    has_fresh = False
    for s, e in spans:
        idx = bisect_right(covered_starts, s) - 1
        if idx >= 0 and covered_ends[idx] >= e:
            continue
        has_fresh = True
        if idx >= 0 and covered_starts[idx] == s:
            del_end = bisect_right(covered_ends, e, lo=idx)
            covered_starts[idx:del_end] = [s]
            covered_ends[idx:del_end] = [e]
        else:
            ins = idx + 1
            if ins == len(covered_starts):
                covered_starts.append(s)
                covered_ends.append(e)
            else:
                del_end = bisect_right(covered_ends, e, lo=ins)
                covered_starts[ins:del_end] = [s]
                covered_ends[ins:del_end] = [e]
    return has_fresh


def _matches_compound_phrase(phrase: str, text_lower: str) -> bool:
    """Match a compound defect phrase against lowercased text with boundary safety."""
    if phrase == "티캠":
        return _RE_TCAM_KO.search(text_lower) is not None
    if phrase == "전손":
        return _RE_JEONSON.search(text_lower) is not None
    bounded = _BOUNDED_COMPOUND_REGEXES.get(phrase)
    if bounded is not None:
        return bounded.search(text_lower) is not None
    return phrase in text_lower

# Malfunction cues that disambiguate neutral EV features from actual defect complaints
MALFUNCTION_CUES: Tuple[str, ...] = (
    "오류", "차단", "과열", "먹통", "방전", "고장", "안 됨", "안됨", "안 돼", "안돼",
    "안 열려", "안 빠져", "안 켜져", "에러",
    "경고등", "중단", "안 켜", "미작동", "소리 안", "소리도 안", "소리안",
    "불량", "버그", "안 나", "꺼지", "꺼짐", "꺼졌"
)
_WEATHERSTRIP_MALFUNCTION_CUES: Tuple[str, ...] = (
    *MALFUNCTION_CUES,
    "이탈", "찢어", "빠져", "빠졌", "빠짐", "덜렁", "들뜸", "들떠", "틈새", "풍절음", "누수",
)


def _has_feature_malfunction_cue(term_lower: str, text_lower: str) -> bool:
    """Return True if a neutral feature term is accompanied by a relevant malfunction cue."""
    cues = _WEATHERSTRIP_MALFUNCTION_CUES if term_lower == "웨더스트립" else MALFUNCTION_CUES
    return any(mc in text_lower for mc in cues)

# Pre-sorted immutable collections for zero-overhead inner loop evaluation
_SORTED_COMPOUND_RULES: Dict[str, Tuple[str, ...]] = {
    cat: tuple(sorted(phrases, key=len, reverse=True))
    for cat, phrases in COMPOUND_DEFECT_RULES.items()
}
_SORTED_NEGATIVE_WORDS: Tuple[str, ...] = tuple(sorted(NEGATIVE_LEXICON.keys(), key=len, reverse=True))
_SORTED_POSITIVE_WORDS: Tuple[str, ...] = tuple(sorted(POSITIVE_LEXICON.keys(), key=len, reverse=True))

_BASE_DEFECT_WORDS: Tuple[str, ...] = (
    "단차", "잡소리", "소음", "누수", "고장", "결함", "불량", "하자", "이음",
    "찌걱찌걱", "흔들림", "떨림", "문제", "이상", "에러",
    "경고등", "오작동", "방전", "버그", "진동", "블랙아웃", "멈춤", "불통", "튕김", "꺼짐",
)
_COMPOUND_NEGATABLE_SYMPTOMS: Tuple[str, ...] = (
    "화재 발생", "완속 충전 불량", "급속 충전 중단", "완속 충전 불가", "급속 충전 불가",
    "충전구 안 열림", "충전 튕김", "충전 끊김", "절연 저항", "절연 파괴",
    "제동 불능", "제동 불가", "스펀지 브레이크", "벽돌 페달", "브레이크 밀림",
    "브레이크 작동안함", "브레이크 안 밟힘", "회생제동 풀림", "회생제동 털림",
    "오토홀드 오류", "오토홀드 풀림", "오토홀드 미작동", "감속기 쇠소리", "감속기 갈리는",
    "모터 고주파", "인버터 고주파", "조향 불능", "핸들 잠김", "핸들 쏠림", "핸들 털림",
    "오토스티어 풀림", "동력 상실", "동력상실", "구동력 상실", "출력 저하",
    "아이페달 풀림", "원페달 풀림", "동결 고착", "시트 삐걱", "도장 불량",
    "수리비 폭탄", "서비스센터 입고 지연", "부품 수급 지연", "대차 거부", "대차 불가",
)
_ALL_DEFECT_TERMS_LIST: List[str] = list(_BASE_DEFECT_WORDS)
for _entry in RAW_SLANG_ENTRIES:
    if _entry.defect_category is not None and _entry.term not in _ALL_DEFECT_TERMS_LIST:
        _ALL_DEFECT_TERMS_LIST.append(_entry.term)
for _comp_term in _COMPOUND_NEGATABLE_SYMPTOMS:
    if _comp_term not in _ALL_DEFECT_TERMS_LIST:
        _ALL_DEFECT_TERMS_LIST.append(_comp_term)

_SINGLE_PART_DEFECT_TERMS: Tuple[str, ...] = tuple(t for t in _ALL_DEFECT_TERMS_LIST if " " not in t)
_MULTI_PART_DEFECT_TERMS: Tuple[Tuple[Tuple[str, ...], str], ...] = tuple(
    (tuple(t.split()), t) for t in _ALL_DEFECT_TERMS_LIST if " " in t
)

MAX_TEXT_LENGTH: int = 50_000

_SARCASM_DEFECT_WORDS: Tuple[str, ...] = (
    "단차", "누수", "워터파크", "불쇼", "화재", "먹통", "벽돌", "고장", "짱개차", "짱깨차"
)
_EXCLUDED_NEGATOR_PATTERNS: Tuple[str, ...] = (
    "안전", "불안", "어처구니없", "어이없", "말도 안", "말도안",
    "납득이 안", "납득안", "안정", "안심", "안내", "안락",
    "대책 없", "대책없", "답이 없", "답없",
    "형편없", "쓸데없", "터무니없", "어림없", "정신없", "부질없", "보잘것없",
    "끊임없", "쉴새없", "끝없", "한없", "어김없", "가차없",
    "할수없", "볼수없", "될수없", "갈수없", "탈수없", "있을수없", "없을수없",
    "어쩔수없", "알수없", "참을수없", "믿을수없", "견딜수없", "피할수없",
    "쓸수없", "줄수없", "살수없", "말할수없",
    "이유없", "원인없", "전조없", "예고없",
    "경고없", "양심없", "개념없", "상식없", "기약없", "변명없",
)
_RE_SAGO_SIP: re.Pattern[str] = re.compile(
    r"사고\s*(?:싶|보니|봐서|서)"
    r"|(?:^|(?<=\s))(?:차|신차|전기차|이거|그거|모델\w*|아이오닉\w*|이브이\w*|이븨\w*|아토\w*|테슬라)\s+사고\s*나(?:서|니|니까)"
)
_RE_ATTACHED_CONCESSIVE: re.Pattern[str] = re.compile(r"(?<![가-힣])[가-힣]+(?:지만|으나)(?=\s|$)")
_SYMPTOM_EMISSION_DEFECTS: Tuple[str, ...] = (
    "잡소리", "소음", "풍절음", "누수", "에러", "이음", "고주파음", "귀신소리",
    "고래소리", "밥솥", "밥솥소리", "경고등", "결함", "고장", "하자", "단차",
    "문제", "이상", "불량",
    "감속기 소음", "모터 소음", "감속기 잡소리", "감속기 이음", "모터 잡소리",
    "인버터 소음", "감속기 쇠소리", "모터 고주파", "인버터 고주파", "모터이음",
    "찌걱찌걱", "버그", "오작동", "진동", "떨림",
)
_ACOUSTIC_EMISSION_DEFECTS: Tuple[str, ...] = (
    "소음", "잡소리", "풍절음", "이음", "고주파음", "귀신소리", "고래소리",
    "밥솥", "밥솥소리", "찌걱찌걱", "모터이음",
    "감속기 소음", "모터 소음", "감속기 잡소리", "감속기 이음", "모터 잡소리",
    "인버터 소음", "감속기 쇠소리", "모터 고주파", "인버터 고주파",
)
_EMISSION_NA_PREFIXES: Tuple[str, ...] = (
    "나오", "나와", "나옴", "나왔", "나요", "나네", "납니",
    "나고", "나서", "나는", "난다", "나면", "났",
)
_EXPECTED_OUTPUT_NOUNS: Tuple[str, ...] = (
    "소리", "바람", "손잡이", "도어캐치", "캐치", "물", "전기", "열", "냉기",
    "온풍", "화면", "영상", "에어컨", "히터", "깜빡이",
)
_HEARSAY_CONTRASTIVE_PREFIXES: Tuple[str, ...] = (
    "난다더니", "들린다더니", "보인다더니", "나온다더니",
    "난다던데", "들린다던데", "보인다던데", "나온다던데",
    "난다길래", "들린다길래", "보인다길래", "나온다길래",
    "난다니", "들린다니", "보인다니", "나온다니",
    "난대서", "들린대서", "보인대서", "나온대서",
    "난다는데", "들린다는데", "보인다는데", "나온다는데",
    "난다지만", "들린다지만", "보인다지만", "나온다지만",
    "난다고", "들린다고", "보인다고", "나온다고",
    "난다며", "들린다며", "보인다며", "나온다며",
    "난다면서", "들린다면서", "보인다면서", "나온다면서",
    "난대", "들린대", "보인대", "나온대",
)
_HEARSAY_QUOTATIVE_ENDINGS: Tuple[str, ...] = (
    "다더니", "다던데", "다길래", "다는데", "다고", "다며", "다면서",
    "다지만", "다니", "대서", "대",
    "다더라", "다더라고", "다잖아", "대잖아", "댔는데", "댔더니",
    "댔어", "댔어요", "댔음", "다던",
    "라더니", "라던데", "라길래", "라는데", "라고", "라며", "라면서",
    "라더라", "라잖아",
)


def _is_hearsay_token(tok: str) -> bool:
    """Return True if token ends with Korean hearsay/quotative inflections (with optional polite '-요')."""
    t = str(tok or "").strip()
    if not t:
        return False
    stem = t[:-1] if len(t) > 1 and t.endswith("요") else t
    return stem.endswith(_HEARSAY_QUOTATIVE_ENDINGS)


_UNSPACED_AN_NA_PERCEPTION: Tuple[str, ...] = (
    "안남", "안나옴", "안나와", "안나요", "안납니다", "안나네", "안나고", "안나서", "안나는", "안나면", "안나오",
    "안난다", "안났",
)
_WATER_SYMPTOM_KEYS: Tuple[str, ...] = ("물 새", "물 샜", "물 차", "물 고이")
_RE_CONCESSIVE_HANDE: re.Pattern[str] = re.compile(r"(?<![가-힣])한데")
_RE_OPERATIONAL_MALFUNCTION: re.Pattern[str] = re.compile(
    r"(?:브레이크|제동|페달)(?:[가이도은는]|\s)+안\s*들"
    r"|(?:충전|작동|동작|인식|연결|업데이트|제동|조향|가속|회생제동)(?:(?:[이도은는]|\s)+안\s*(?:되|돼|됨|됐)|(?:하지|되지)\s*않)"
)


_RICE_COOKER_ACOUSTIC_CUES: Tuple[str, ...] = (
    "소리", "취사소리", "이음", "고주파", "모터", "인버터", "잡소리",
)


def _matches_symptom_predicate(symptom: str, text_str: str, text_lower: Optional[str] = None) -> bool:
    """Check a single SYMPTOM_PREDICATES term with water-leak and rice-cooker appliance guards."""
    if symptom in _WATER_SYMPTOM_KEYS:
        return _RE_WATER_LEAK.search(text_str) is not None
    if symptom == "밥솥":
        if "밥솥" not in text_str:
            return False
        if _RE_RICE_COOKER_APP.search(text_str) and not any(
            cue in text_str for cue in _RICE_COOKER_ACOUSTIC_CUES
        ):
            return False
        return True
    if any("a" <= ch <= "z" or "A" <= ch <= "Z" for ch in symptom):
        low = text_lower if text_lower is not None else text_str.lower()
        return symptom.lower() in low
    return symptom in text_str


def _has_symptom_predicate(text_str: str) -> bool:
    """Check SYMPTOM_PREDICATES against text_str with boundary safety for water-leak and rice-cooker terms."""
    text_lower = text_str.lower()
    for symptom in SYMPTOM_PREDICATES:
        if _matches_symptom_predicate(symptom, text_str, text_lower=text_lower):
            return True
    return _RE_OPERATIONAL_MALFUNCTION.search(text_str) is not None
_SPACED_EOPDA_SUBJECTS: Tuple[str, ...] = (
    "대책", "대책이", "대책도",
    "답", "답이", "답도",
    "어이", "어이가",
    "어처구니", "어처구니가",
    "양심", "양심이",
    "개념", "개념이",
    "상식", "상식이",
    "이유", "이유가", "이유도",
    "원인", "원인이", "원인도",
    "전조", "전조가", "전조도",
    "예고", "예고가", "예고도",
    "경고", "경고가", "경고도",
    "새",
    "끊임", "정신", "정신이", "끝", "한", "어김", "가차",
    "형편", "쓸데", "터무니", "어림", "부질", "보잘것", "보잘것이",
    "기약", "기약이", "변명", "변명이", "쉴새",
)
_MALFUNCTION_VERBS: Tuple[str, ...] = (
    "되고", "된다", "돼서", "됨", "돼", "되", "됐",
    "열리고", "열려", "열림", "열린다", "열리", "열렸",
    "켜지고", "켜져", "켜짐", "켜진다", "켜지", "켜졌",
    "꺼지고", "꺼져", "꺼짐", "꺼진다", "꺼지", "꺼졌",
    "걸리고", "걸려", "걸림", "걸린다",
    "빠지고", "빠져", "빠짐", "빠진다",
    "먹히고", "먹혀", "먹힘", "먹힌다",
    "나오고", "나와", "나옴", "나온다", "나오", "나왔",
    "돌아가고", "돌아가", "돌아감", "돌아간다",
    "작동하고", "작동해", "작동함", "작동된다", "작동",
    "잡히고", "잡혀", "잡힘", "잡힌다", "잡히", "잡혔",
    "고쳐지고", "고쳐져", "고쳐짐", "고쳐진다", "고쳐",
    "고치고", "고치면", "고치지", "고치", "고쳤", "고침",
    "해결되고", "해결돼", "해결됨", "해결된다", "해결",
    "사라지고", "사라져", "사라짐", "사라진다", "사라지", "사라졌", "사라진",
    "없어지고", "없어져", "없어짐", "없어진다", "없어지", "없어졌", "없어진",
    "풀리고", "풀려", "풀림", "풀린다", "풀리", "풀렸",
    "줄어들고", "줄어들어", "줄어듦", "줄어든다", "줄어",
    "멈추고", "멈춰", "멈춤", "멈춘다", "멈추", "멈췄", "멈춘",
    "밟히", "밟혀", "밟힘", "밟힌", "밟혔",
    "뽑히", "뽑혀", "뽑힘", "뽑힌",
    "닦이", "닦여", "닦임", "닦인",
    "들어오", "들어와", "들어옴", "들어온", "들어왔",
    "들어", "들고", "들지", "듦", "든다",
    "움직이", "움직여", "움직임", "움직인", "움직였",
    "닫히고", "닫혀", "닫힘", "닫힌다", "닫히", "닫혔",
    "잠기고", "잠겨", "잠김", "잠긴다", "잠기", "잠겼",
    "맞아", "맞고", "맞지", "맞는", "맞음", "맞다", "맞네", "맞습", "맞으", "맞췄", "맞춰", "맞추",
    "내려가", "내려감", "내려간", "내려갔",
    "올라가", "올라감", "올라간", "올라갔",
    "나가고", "나감", "나간다", "나간", "나갔", "나가",
    "접히", "접혀", "접힘", "접힌", "접혔",
    "펴지", "펴져", "펴짐", "펴진", "펴졌",
    "꽂히", "꽂혀", "꽂힘", "꽂힌", "꽂혔",
    "물리", "물려", "물림", "물린", "물렸",
    "마르", "마름", "마른", "말라",
)
_MULTI_CHAR_NEGATORS: Tuple[str, ...] = tuple(
    neg
    for neg in NEGATORS
    if neg not in ("안", "못", "없", "불가", "전혀", "결코", "1도", "하나도")
    and not neg.startswith("없")
)
_CLAUSE_LINKING_PREDICATE_ENDINGS: Tuple[str, ...] = (
    "는데", "은데", "한데", "닌데", "던데", "건데", "인데",
    "는데도", "은데도", "는데요", "은데요", "한데요",
    "지만", "지만도", "으나", "면서", "더니", "니까", "아니라",
    "없고", "않고", "아니고", "나고", "났고", "되고", "됐고", "이고", "하고", "뜨고", "들고",
    "지고", "려고", "다고", "라고", "냐고", "자고", "말고", "빼고", "그리고",
)
_POSITIVE_CLAUSE_LINKING_ENDINGS: Tuple[str, ...] = (
    "고", "는데", "은데", "한데", "닌데", "던데", "건데", "인데",
    "는데도", "은데도", "는데요", "은데요", "한데요",
    "지만", "지만도", "으나", "면서", "더니", "니까",
)
_ANHAM_OPERATIONAL_PREFIXES: Tuple[str, ...] = (
    "작동", "동작", "해결", "수리", "개선", "조치", "처리",
    "반응", "충전", "인식", "연결", "교체", "업데이트",
    "대차", "보증", "교환", "점검",
)
_REMEDIATION_REFUSAL_VERBS: Tuple[str, ...] = (
    "해주", "해줘", "해줬", "해줌", "해줍", "해줄",
    "받아주", "받아줘", "받아줬", "받아줌",
)
_BECOME_VERBS: Tuple[str, ...] = ("되고", "된다", "돼서", "됨", "돼", "되", "됐")
_PURE_DEFECT_NOUNS: Tuple[str, ...] = (
    "누수", "고장", "결함", "단차", "방전", "화재", "에러", "오작동",
    "불량", "하자", "소음", "잡소리", "이음", "떨림", "흔들림", "진동",
    "먹통", "벽돌", "블랙아웃", "급발진", "롤백", "피시테일", "피쉬테일",
    "열폭주", "전손", "통교체", "경고등", "문제", "이상", "풍절음",
    "파손", "꺼짐", "찌걱",
)
_OPERATIONAL_OR_REMEDIATION_NOUNS: Tuple[str, ...] = (
    "충전", "작동", "동작", "시동", "주행", "운행", "운전", "브레이크", "제동", "가속", "회생제동",
    "오토홀드", "연결", "인식", "업데이트", "조향", "핸들", "도어", "손잡이",
    "도어캐치", "캐치", "창문", "트렁크", "히터", "에어컨", "와이퍼",
    "깜빡이", "v2l", "터치", "수리", "해결", "조치", "처리", "개선", "교체",
    "입고", "대차", "a/s",
    "대화", "통화", "수면", "잠", "집중", "청취", "통행", "주차",
)
_POSITIVE_PREDICATE_PREFIXES: Tuple[str, ...] = (
    "좋", "편하", "편리", "괜찮", "만족", "쾌적", "부드럽", "부드러",
    "조용", "깔끔", "예쁘", "이쁘", "훌륭", "완벽", "안전",
)
_CAUSAL_CONSEQUENCE_MARKERS: Tuple[str, ...] = ("때문에", "탓에")
_NPI_ADVERB_TOKENS: Tuple[str, ...] = (
    "전혀", "절대", "결코", "하나도", "1도", "아예", "그다지", "별로",
    "거의", "좀처럼", "전반적으로", "크게", "아주", "매우", "너무",
)
_DEFECT_NEGATABLE_JI_EXACT_STEMS: Tuple[str, ...] = ("있", "들리", "보이", "느껴지", "새", "크", "많", "잦", "거슬리")
_DEFECT_NEGATABLE_JI_SUFFIX_STEMS: Tuple[str, ...] = ("심하", "심각하", "발생하", "나타나", "고장나", "문제되")
_PASSIVE_OCCURRENCE_JI_SUFFIX_STEMS: Tuple[str, ...] = ("발견되", "확인되", "감지되", "체감되", "관찰되")
_ATTACHED_AFFIRMATIVE_SUFFIXES: Tuple[str, ...] = (
    "있음", "있고", "있다", "있어", "있는데", "있네요", "있습니다", "있어요",
    "났음", "났다", "났는데", "났어", "났어요", "났네요", "났습니다", "났고", "나서", "나고", "나네요", "납니다",
    "들림", "들려", "들려요", "들린다", "들리네", "들리네요", "들립니다", "들리고", "들려서", "들리는데", "들렸",
    "보임", "보여", "보여요", "보인다", "보이네", "보이네요", "보입니다", "보이고", "보여서", "보이는데", "보였",
    "느껴짐", "느껴져", "느껴져요", "느껴진다", "느껴지네", "느껴지네요", "느껴집니다", "느껴지고", "느껴져서", "느껴지는데", "느껴졌",
    "고장남", "고장나서", "고장나고", "고장나네", "고장나다", "고장납니다", "고장나는데", "고장났",
    "심함", "심해", "심해서", "심한", "심하네", "심하다", "심합니다", "심해요", "심했",
    "발생", "생김", "생겼", "생겨", "터짐", "터졌", "터져",
    "됨", "됐다", "됐어", "됐어요", "됐음", "됐는데", "됐네요", "됐습니다", "됐고", "돼서",
    "떴는데", "떴음", "떴다", "떴어요", "떴네요", "떴습니다", "떠서", "뜨고", "뜸",
)


def _matches_negated_defect_term(negated_term: str, target_term: str) -> bool:
    """Match a negated defect term against a slang/lexicon term without cross-compound substring bleeding."""
    neg_low = negated_term.lower()
    tgt_low = target_term.lower()
    if neg_low == tgt_low:
        return True
    if neg_low != "이상" and " " in (neg_low + tgt_low):
        return neg_low.replace(" ", "") == tgt_low.replace(" ", "")
    return False


_NOUN_ONLY_NEGATIVE_LEXICON: FrozenSet[str] = frozenset({
    "고장", "결함", "불량", "사고", "스트레스", "최악", "문제", "하자",
    "소음", "이음", "진동", "경고등", "오작동", "방전", "에러", "버그",
    "블랙아웃", "불통",
})
_NOUN_CASE_PARTICLES: Tuple[str, ...] = (
    "이나", "이랑", "으로", "에서", "까지", "부터",
    "이", "가", "은", "는", "을", "를", "의", "에", "로", "도", "만", "나", "랑", "와", "과",
)


_EOPDA_HEARSAY_CONTRASTIVE_PREFIXES: Tuple[str, ...] = (
    "없기는", "없다더니", "없다는데", "없다지만", "없다길래",
    "없다던데", "없다니", "없대서", "없긴",
    "없다고", "없다며", "없다면서", "없대",
)
_COPULA_AFFIRMATIVE_EXACT: Tuple[str, ...] = ("이다", "임", "이네", "이야", "이고")
_COPULA_AFFIRMATIVE_PREFIXES: Tuple[str, ...] = (
    "이에요", "예요", "입니다", "이네요", "이었", "이였", "이군요", "이구나",
)
_EOPDA_CONTRASTIVE_FOLLOWERS: Tuple[str, ...] = (
    "개뿔", "커녕", "무슨", "개뿔이", "들었는데", "하더니", "해서", "했으나", "봤는데",
)
_QUOTATIVE_ENDINGS: Tuple[str, ...] = ("다고", "라고", "냐고", "자고")
_DOUBLE_NEGATION_NOUNS: Tuple[str, ...] = (
    "건", "게", "것", "것은", "것이", "것도",
    "거", "거는", "거도",
    "편", "편은", "편이", "편도",
)
_SIMHAN_NOMINALIZED_TOKENS: Tuple[str, ...] = tuple("심한" + n for n in _DOUBLE_NEGATION_NOUNS)
_COPULA_NEG_SUFFIXES: Tuple[str, ...] = ("아니", "아님", "아냐", "아닙니다")
_EOPNEUN_DN_TOKENS: Tuple[str, ...] = tuple("없는" + n for n in _DOUBLE_NEGATION_NOUNS)
_NEUN_DN_TOKENS: Tuple[str, ...] = tuple("는" + n for n in _DOUBLE_NEGATION_NOUNS)
_DN_ATTACHED_EOPNEUN_PATTERNS: Tuple[str, ...] = tuple(
    "없는" + n + neg for n in _DOUBLE_NEGATION_NOUNS for neg in _COPULA_NEG_SUFFIXES
)
_DN_ATTACHED_NEUN_PATTERNS: Tuple[str, ...] = tuple(
    "는" + n + neg for n in _DOUBLE_NEGATION_NOUNS for neg in _COPULA_NEG_SUFFIXES
)
_DN_NOUN_COPULA_PREFIXES: Tuple[str, ...] = tuple(
    n + neg for n in _DOUBLE_NEGATION_NOUNS for neg in _COPULA_NEG_SUFFIXES
)


def _skip_npi_adverbs(tokens: List[str], pos: int) -> int:
    """Advance pos past any NPI adverb tokens."""
    while pos < len(tokens) and str(tokens[pos] or "").strip().lower() in _NPI_ADVERB_TOKENS:
        pos += 1
    return pos


def _is_copula_neg_tail(tail: str) -> bool:
    """Return True if tail is a Korean copula negator ('아님', '아니...', '아냐...', '아닙니다')."""
    return tail == "아님" or tail.startswith(("아니", "아냐", "아닙니다"))


def _double_negation_span_end(tokens: List[str], idx: int) -> Optional[int]:
    """Return inclusive index of trailing '아니...' token if idx starts a Korean double-negation phrase."""
    tok = str(tokens[idx] or "").strip()
    if not tok:
        return None
    if any(p in tok for p in _DN_ATTACHED_EOPNEUN_PATTERNS):
        return idx
    if tok.startswith("안") and any(p in tok for p in _DN_ATTACHED_NEUN_PATTERNS):
        return idx
    if tok.endswith("없는") or tok.endswith(_EOPNEUN_DN_TOKENS) or (
        tok.startswith("안") and (tok.endswith("는") or tok.endswith(_NEUN_DN_TOKENS))
    ):
        if tok.endswith(("없는", "는")):
            if idx + 2 < len(tokens) and str(tokens[idx + 1] or "").strip() in _DOUBLE_NEGATION_NOUNS:
                tail_idx = _skip_npi_adverbs(tokens, idx + 2)
                if tail_idx < len(tokens) and _is_copula_neg_tail(str(tokens[tail_idx] or "").strip()):
                    return tail_idx
            if idx + 1 < len(tokens):
                nxt = str(tokens[idx + 1] or "").strip()
                if nxt.startswith(_DN_NOUN_COPULA_PREFIXES):
                    return idx + 1
        else:
            tail_idx = _skip_npi_adverbs(tokens, idx + 1)
            if tail_idx < len(tokens) and _is_copula_neg_tail(str(tokens[tail_idx] or "").strip()):
                return tail_idx
    elif tok.startswith("안") and not any(p in tok for p in _EXCLUDED_NEGATOR_PATTERNS):
        if any(
            p in tok
            for p in (
                "지않", "진않", "질않", "지는않", "지도않",
                "지못", "진못", "질못", "지는못", "지도못",
            )
        ):
            return idx
        if tok.endswith(("지", "질", "진", "지는", "지도")):
            tail_idx = _skip_npi_adverbs(tokens, idx + 1)
            if tail_idx < len(tokens) and str(tokens[tail_idx] or "").strip().startswith(("않", "못")):
                return tail_idx
    if tok == "안" and idx + 1 < len(tokens):
        nxt = str(tokens[idx + 1] or "").strip()
        if any(
            p in nxt
            for p in (
                *_DN_ATTACHED_NEUN_PATTERNS,
                "지않", "진않", "질않", "지는않", "지도않",
                "지못", "진못", "질못", "지는못", "지도못",
            )
        ):
            return idx + 1
        if nxt.endswith(("지", "질", "진", "지는", "지도")):
            tail_idx = _skip_npi_adverbs(tokens, idx + 2)
            if tail_idx < len(tokens) and str(tokens[tail_idx] or "").strip().startswith(("않", "못")):
                return tail_idx
        if nxt.endswith("는"):
            if idx + 3 < len(tokens) and str(tokens[idx + 2] or "").strip() in _DOUBLE_NEGATION_NOUNS:
                tail_idx = _skip_npi_adverbs(tokens, idx + 3)
                if tail_idx < len(tokens) and _is_copula_neg_tail(str(tokens[tail_idx] or "").strip()):
                    return tail_idx
            if idx + 2 < len(tokens) and str(tokens[idx + 2] or "").strip().startswith(_DN_NOUN_COPULA_PREFIXES):
                return idx + 2
        elif nxt.endswith(_NEUN_DN_TOKENS) and idx + 2 < len(tokens):
            tail_idx = _skip_npi_adverbs(tokens, idx + 2)
            if tail_idx < len(tokens) and _is_copula_neg_tail(str(tokens[tail_idx] or "").strip()):
                return tail_idx
    return None


def _slice_forward_negation_window(
    tokens: List[str],
    start: int,
    check_from: int,
    max_end: int,
) -> List[str]:
    """Slice forward negation window, stopping after any clause-linking predicate token."""
    end = min(len(tokens), max_end)
    last_defect_idx = check_from - 1
    if (
        0 <= last_defect_idx < len(tokens)
        and not tokens[last_defect_idx].startswith("없")
        and not tokens[last_defect_idx].endswith(_QUOTATIVE_ENDINGS)
        and tokens[last_defect_idx].endswith(_CLAUSE_LINKING_PREDICATE_ENDINGS)
    ):
        return tokens[start:check_from]
    k = check_from
    while k < end:
        tok = tokens[k]
        dn_end = _double_negation_span_end(tokens, k)
        if dn_end is not None:
            end = min(len(tokens), max(end, dn_end + 1))
        if (
            tok.startswith("없")
            and k + 1 < len(tokens)
            and (
                tokens[k + 1] in _EOPDA_CONTRASTIVE_FOLLOWERS
                or (tok == "없을" and tokens[k + 1].startswith("줄"))
            )
        ):
            k += 1
            continue
        if tok.endswith(_CLAUSE_LINKING_PREDICATE_ENDINGS):
            return tokens[start:k + 1]
        k += 1
    return tokens[start:end]
_SLANG_TERM_LOWER_PAIRS: Tuple[Tuple[SlangEntry, str, str], ...] = tuple(
    (entry, unicodedata.normalize("NFC", entry.term), unicodedata.normalize("NFC", entry.term).lower())
    for entry in RAW_SLANG_ENTRIES
)


# Pre-compiled regex for stripping invalid characters: null bytes, non-printable control chars,
# zero-width spaces, Trojan Source / Unicode BiDi overrides, unpaired surrogates, BOM, and Unicode non-characters.
RE_INVALID_CHARS: re.Pattern[str] = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\u202a-\u202e\u2060\u2066-\u2069\ud800-\udfff\ufeff\ufffe\uffff]"
)
RE_UNICODE_SPACES: re.Pattern[str] = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
FULLWIDTH_TRANS: Dict[int, int] = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}


def sanitize_text(val: Any, max_len: int = MAX_TEXT_LENGTH) -> str:
    """Safely coerces input to str, strips null bytes, control chars, BiDi overrides & surrogates,
    normalizes NFC, and caps length."""
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, (bytes, bytearray)):
        val_str = _decode_bytes_safely(val)
    elif isinstance(val, str):
        val_str = val
    else:
        try:
            val_str = str(val)
        except Exception:
            return ""

    if not val_str:
        return ""

    try:
        limit = max(0, int(max_len)) if (max_len is not None and not isinstance(max_len, bool)) else MAX_TEXT_LENGTH
    except (ValueError, TypeError, OverflowError):
        limit = MAX_TEXT_LENGTH
    if limit == 0:
        return ""
    if len(val_str) > limit:
        val_str = val_str[:limit]

    val_str = RE_INVALID_CHARS.sub("", val_str)
    val_str = RE_UNICODE_SPACES.sub(" ", val_str)
    val_str = val_str.translate(FULLWIDTH_TRANS)
    val_str = val_str.strip()

    return unicodedata.normalize("NFC", val_str)


def normalize_date(date_val: Any, default: Optional[str] = None) -> str:
    """Safely normalizes any date representation (ISO 8601, Korean format, timestamps) to YYYY-MM-DD."""
    res = parse_date_str(date_val)
    return res if res else (default or "")


class DefectClassifier:
    """4-Stage Contextual Filtering and Defect Classification Engine."""

    def __init__(self, spam_filter: Optional[SpamFilter] = None) -> None:
        self.spam_filter = spam_filter or SpamFilter()
        self.negator_tokens = set(NEGATORS)
        self.super_intensifiers = SUPER_INTENSIFIERS
        self.standard_intensifiers = STANDARD_INTENSIFIERS
        self.diminishers = DIMINISHERS
        self.concessives = set(CONCESSIVES)
        self._sorted_concessives: Tuple[str, ...] = tuple(sorted(self.concessives, key=len, reverse=True))

    def normalize_date(self, date_val: Any, default: Optional[str] = None) -> str:
        """Instance method to normalize dates."""
        return normalize_date(date_val, default=default)

    # -----------------------------------------------------------------
    # STAGE 1: Noise & Exclusion Filter
    # -----------------------------------------------------------------
    def evaluate_stage1_noise(
        self,
        text: Any,
        url: Any = "",
        slang_matches: Optional[List[SlangEntry]] = None,
        _pre_sanitized: bool = False,
    ) -> Tuple[bool, str]:
        """Delegate Stage 1 noise filtering to SpamFilter with bulletproof null-checks."""
        if (
            type(self.spam_filter).evaluate_stage1_noise is SpamFilter.evaluate_stage1_noise
            and "evaluate_stage1_noise" not in getattr(self.spam_filter, "__dict__", {})
        ):
            return self.spam_filter.evaluate_stage1_noise(
                text, url, slang_matches=slang_matches, _pre_sanitized=_pre_sanitized
            )
        return self.spam_filter.evaluate_stage1_noise(text, url)

    # -----------------------------------------------------------------
    # STAGE 2: Ownership Anchor & Operational Symptom Verification
    # -----------------------------------------------------------------
    def evaluate_stage2_ownership(
        self,
        text: Any,
        slang_matches: Optional[List[SlangEntry]] = None,
        _pre_sanitized: bool = False,
    ) -> Tuple[bool, str]:
        """Verify real ownership anchor and operational symptom predicates.

        Returns:
            (is_authentic_owner, reason)
        """
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        if not text_str or len(text_str) <= 1:
            return False, "Missing first-person ownership anchor: empty or single-character text"

        # Foreign language post without Korean text
        if not RE_HANGUL.search(text_str):
            return False, "Missing first-person ownership anchor: foreign language post without verified ownership experience"

        text_lower = text_str.lower()
        operational_anchors = [
            "시동", "시동 걸", "시동 켰", "시동 켜", "주행 중", "주행하", "주행했",
            "운전 중", "운전하", "운전했", "차를 몰", "몰았", "충전기 꽂", "충전 중", "충전하",
            "회전교차로", "교차로", "갓길", "골목길", "유턴"
        ]
        has_anchor = (
            any(anchor and anchor.lower() in text_lower for anchor in OWNERSHIP_ANCHORS)
            or any(op in text_str for op in operational_anchors)
        )
        if "깜빡이" in text_str and not any(mc in text_lower for mc in MALFUNCTION_CUES):
            has_symptom = (
                any(
                    _matches_symptom_predicate(symptom, text_str, text_lower=text_lower)
                    for symptom in SYMPTOM_PREDICATES
                    if symptom != "깜빡이"
                )
                or _RE_OPERATIONAL_MALFUNCTION.search(text_str) is not None
            )
        else:
            has_symptom = _has_symptom_predicate(text_str)

        # If text explicitly mentions defect slang or defect nouns, treat symptom as verified
        matched_slang = slang_matches if slang_matches is not None else find_matching_slang(text_str)
        feature_terms = {"v2l", "깜빡이", "웨더스트립"}
        for e in matched_slang:
            if e.defect_category is not None:
                term_lower = e.term.lower()
                if term_lower in feature_terms:
                    if _has_feature_malfunction_cue(term_lower, text_lower):
                        has_symptom = True
                        break
                else:
                    has_symptom = True
                    break

        defect_keywords = [
            "고장", "결함", "오작동", "버그", "불량", "하자", "긁", "안 닦",
            "튕김", "에러", "불통", "누수", "화재", "멈춤", "블랙아웃", "물이 흥건", "물 고이",
            "물 차", "물 새", "워터파크", "동력 상실", "경고등",
            "소음", "잡소리", "이음", "떨림", "흔들림", "진동", "단차",
            "방전", "파손", "통교체", "전손",
            "iccu", "bms", "피시테일", "피쉬테일", "fishtail", "도어캐치", "스펀지 브레이크", "열폭주",
            "꺼지", "꺼짐", "꺼졌", "소리도 안"
        ]
        if any(
            (_RE_DEFECT_HAJA.search(text_lower) is not None)
            if dk == "하자"
            else (
                (_RE_DEFECT_GOJANG.search(text_lower) is not None)
                if dk == "고장"
                else (
                    (_RE_DEFECT_IEUM.search(text_lower) is not None)
                    if dk == "이음"
                    else (
                        (_RE_JEONSON.search(text_lower) is not None)
                        if dk == "전손"
                        else (
                            (_RE_WATER_LEAK.search(text_lower) is not None)
                            if dk in _WATER_SYMPTOM_KEYS
                            else (_matches_compound_phrase(dk, text_lower) if dk in ("iccu", "bms") else (dk in text_lower))
                        )
                    )
                )
            )
            for dk in defect_keywords
        ):
            has_symptom = True

        # Check for bystander / third-person trolling without genuine owner experience
        bystander_targets = ["흉기충들", "개슬람들", "테슬람들", "짱깨들", "호구들", "흉기충", "개슬람", "테슬람", "짱깨", "호구"]
        bystander_wishes = ["봐야 정신", "정신차리", "멸망", "꼴좋다", "꼴 좋다", "못한 놈", "꼬라지", "멈춰봐야", "터져봐야", "불타봐야", "당해봐야"]
        if any(bt in text_str for bt in bystander_targets) and any(bw in text_str for bw in bystander_wishes):
            return False, "Missing ownership anchor: bystander flame war / trolling without owner experience"

        if not has_anchor:
            return False, "Missing first-person ownership anchor"
        if not has_symptom:
            return False, "Missing operational malfunction symptom"

        return True, "Verified authentic owner experience"

    # -----------------------------------------------------------------
    # STAGE 3: Negation, Concessive Scoping, & Sarcasm Resolution
    # -----------------------------------------------------------------
    def evaluate_stage3_scoping(
        self,
        text: Any,
        slang_matches: Optional[List[SlangEntry]] = None,
        _pre_sanitized: bool = False,
    ) -> Dict[str, Any]:
        """Perform token-level negation, concessive clause reweighting, and sarcasm inversion.

        Returns analysis dict with polarity, negation status, sarcasm status.
        """
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        if not text_str:
            return {
                "polarity": 0.0,
                "is_sarcastic": False,
                "negated_defects": [],
                "matched_terms": [],
            }

        # Split into sentences or clauses using pre-compiled regex and mid-clause concessives
        raw_split = _RE_CLAUSE_SPLIT_CAPTURE.split(text_str, maxsplit=500)
        clauses = raw_split[0::2][:500]
        delims = raw_split[1::2][:499]
        expanded_clauses: List[str] = []
        preceded_by_comma: List[bool] = []
        truncated = len(RE_CLAUSE_SPLIT.split(text_str, maxsplit=501)) > 500
        for c_idx, raw_c in enumerate(clauses):
            if not str(raw_c or "").strip():
                continue
            remaining_cap = 1000 - len(expanded_clauses)
            if remaining_cap <= 0:
                truncated = True
                break
            sub_clauses, sub_trunc = self._expand_clauses_with_truncation([raw_c], max_clauses=remaining_cap)
            if sub_trunc:
                truncated = True
            if not sub_clauses:
                continue
            is_comma_bound = (
                c_idx > 0
                and (c_idx - 1) < len(delims)
                and delims[c_idx - 1].strip() == ","
            )
            for s_idx, sub_c in enumerate(sub_clauses):
                expanded_clauses.append(sub_c)
                preceded_by_comma.append(is_comma_bound and s_idx == 0)
            if sub_trunc:
                break

        is_sarcastic = self._detect_sarcasm(text_str, _pre_sanitized=True)

        # Evaluate negation per clause so negators do not bleed across clause boundaries,
        # and only mark a defect globally negated if it is never affirmed in any clause.
        clause_negated_list: List[Set[str]] = []
        clause_affirmed_list: List[Set[str]] = []
        all_negated: List[str] = []
        seen_negated: Set[str] = set()
        all_affirmed: Set[str] = set()
        unique_token_budget = 5000
        clause_cache: Dict[str, Tuple[Set[str], Set[str]]] = {}
        evaluated_clauses: List[str] = []
        for clause in expanded_clauses:
            cached_res = clause_cache.get(clause)
            if cached_res is not None:
                c_neg, c_aff = cached_res
                evaluated_clause_text = clause
            else:
                clause_tokens = RE_TOKENS.findall(clause)
                if unique_token_budget <= 0:
                    truncated = True
                    break
                clause_trimmed = len(clause_tokens) > unique_token_budget
                if clause_trimmed:
                    clause_tokens = clause_tokens[:unique_token_budget]
                    truncated = True
                    evaluated_clause_text = " ".join(clause_tokens)
                else:
                    evaluated_clause_text = clause
                unique_token_budget -= len(clause_tokens)
                c_neg, c_aff = self._detect_negated_defects_in_clause(
                    clause_tokens, text_str=evaluated_clause_text
                )
                if not clause_trimmed:
                    clause_cache[clause] = (c_neg, c_aff)
            evaluated_clauses.append(evaluated_clause_text)
            clause_negated_list.append(set(c_neg))
            clause_affirmed_list.append(set(c_aff))
            for dw in c_neg:
                if dw not in seen_negated:
                    seen_negated.add(dw)
                    all_negated.append(dw)
            all_affirmed.update(c_aff)

        if len(evaluated_clauses) < len(expanded_clauses):
            truncated = True
        expanded_clauses = evaluated_clauses
        preceded_by_comma = preceded_by_comma[: len(evaluated_clauses)]

        # Propagate trailing negation backward across comma-separated bare defect noun enumerations
        # (e.g. '방전이나 버그, 진동, 블랙아웃, 멈춤 전혀 없어요').
        noun_particles = ("이나", "이랑", "이", "가", "은", "는", "도", "만", "나", "랑", "와", "과")
        for idx in range(len(evaluated_clauses) - 1, 0, -1):
            if not (
                preceded_by_comma[idx]
                and clause_negated_list[idx]
                and not clause_affirmed_list[idx]
                and not clause_negated_list[idx - 1]
                and not clause_affirmed_list[idx - 1]
            ):
                continue
            prev_clause = evaluated_clauses[idx - 1].strip()
            if not prev_clause:
                continue
            if (
                any(conc in prev_clause for conc in self.concessives)
                or _RE_ATTACHED_CONCESSIVE.search(prev_clause) is not None
            ):
                continue
            prev_tokens = RE_TOKENS.findall(prev_clause)
            if not prev_tokens:
                continue
            last_tok_low = prev_tokens[-1].lower()
            bare_last = last_tok_low
            for p_sfx in noun_particles:
                if bare_last.endswith(p_sfx) and len(bare_last) > len(p_sfx):
                    bare_last = bare_last[: -len(p_sfx)]
                    break
            if not any(
                bare_last == dw.lower() or bare_last.endswith(dw.lower())
                for dw in _SINGLE_PART_DEFECT_TERMS
            ):
                continue
            prev_low = prev_clause.lower()
            comma_non_negatable = {"깜빡이", "v2l", "dsm", "mcu", "tcam", "hud", "아이오닉", "이븨", "이브이", "모델와이"}
            for dw in _SINGLE_PART_DEFECT_TERMS:
                dw_low = dw.lower()
                if dw_low in comma_non_negatable or dw_low not in prev_low:
                    continue
                if dw_low == "하자" and _RE_DEFECT_HAJA.search(prev_low) is None:
                    continue
                if dw_low == "고장" and _RE_DEFECT_GOJANG.search(prev_low) is None:
                    continue
                if dw_low == "전손" and _RE_JEONSON.search(prev_low) is None:
                    continue
                if dw_low == "티캠" and _RE_TCAM_KO.search(prev_low) is None:
                    continue
                if dw_low == "이음" and _RE_DEFECT_IEUM.search(prev_low) is None:
                    continue
                if dw_low == "iccu" and _RE_BOUNDED_ICCU.search(prev_low) is None:
                    continue
                if dw_low == "메기" and _RE_MEGI.search(prev_low) is None:
                    continue
                if dw_low == "밥솥" and _RE_RICE_COOKER_APP.search(prev_clause) is not None and not any(
                    cue in prev_clause for cue in _RICE_COOKER_ACOUSTIC_CUES
                ):
                    continue
                if dw_low == "이상":
                    prev_tokens_low = [t.lower() for t in prev_tokens]
                    has_real_isang = any(
                        "이상" in t
                        and not any(ch.isdigit() for ch in t)
                        and not t.startswith(("더이상", "그이상", "이이상"))
                        and (ti == 0 or (prev_tokens_low[ti - 1] not in ("더", "그", "이") and not any(ch.isdigit() for ch in prev_tokens_low[ti - 1])))
                        for ti, t in enumerate(prev_tokens_low)
                    )
                    if not has_real_isang:
                        continue
                clause_negated_list[idx - 1].add(dw)
                if dw not in seen_negated:
                    seen_negated.add(dw)
                    all_negated.append(dw)

        evaluated_text = " ".join(evaluated_clauses) if truncated else text_str

        negated_defects = [dw for dw in all_negated if dw not in all_affirmed]

        # If every sarcasm-triggering defect noun in the text was explicitly negated,
        # treat it as genuine owner praise rather than sarcastic inversion.
        if is_sarcastic and negated_defects:
            negated_set = set(negated_defects)
            present_defect_words = [w for w in _SARCASM_DEFECT_WORDS if w in evaluated_text]
            if present_defect_words and all(
                any(w in neg or neg in w for neg in negated_set)
                for w in present_defect_words
            ):
                is_sarcastic = False

        # Polarity calculation with concessive handling
        polarity, matches = self._calculate_polarity(
            clauses,
            is_sarcastic,
            negated_defects,
            text_str=evaluated_text,
            slang_matches=slang_matches if not truncated else None,
            clause_negated_list=clause_negated_list,
            expanded_clauses=expanded_clauses,
        )

        return {
            "polarity": polarity,
            "is_sarcastic": is_sarcastic,
            "negated_defects": negated_defects,
            "matched_terms": matches,
            "truncated": truncated,
            "evaluated_text": evaluated_text,
        }

    def _detect_sarcasm(self, text: Any, _pre_sanitized: bool = False) -> bool:
        """Detect sarcastic praise: defect noun + superlative praise + laughing markers."""
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        if not text_str:
            return False
        has_defect_word = any(w in text_str for w in _SARCASM_DEFECT_WORDS)
        has_praise_word = any(pw in text_str for pw in SARCASM_PRAISE_WORDS)
        has_laughing = any(lm in text_str for lm in LAUGHING_MARKERS)

        return has_defect_word and has_praise_word and has_laughing

    @staticmethod
    def _is_acoustic_emission_context(
        window: List[str],
        subj_end: int,
        verb_part: str,
        allow_emission_negation: bool,
    ) -> bool:
        """Return True if an acoustic defect or auditory verb ('들리-') allows '소리가' as its subject."""
        return bool(
            allow_emission_negation
            and (
                any(
                    ac in tok.lower()
                    for tok in window[:subj_end]
                    for ac in _ACOUSTIC_EMISSION_DEFECTS
                )
                or verb_part.startswith(("들리", "들려", "들렸", "들림", "들음", "들린", "들립"))
            )
        )

    @staticmethod
    def _has_causal_or_other_subject(
        window: List[str],
        an_idx: int,
        subj_end: int,
        is_acoustic_defect: bool,
    ) -> bool:
        """Return True if a causal marker or intervening subject separates the defect from '안'."""
        return any(
            any(cm in prev for cm in _CAUSAL_CONSEQUENCE_MARKERS)
            for prev in window[:an_idx]
        ) or any(
            prev.endswith(("이", "가"))
            and prev not in ("많이", "같이", "없이")
            and not (is_acoustic_defect and prev in ("소리가", "소리도"))
            and not any(dn in prev.lower() for dn in _PURE_DEFECT_NOUNS)
            for prev in window[subj_end:an_idx]
        )

    @staticmethod
    def _can_negate_emission_verb(
        window: List[str],
        an_idx: int,
        subj_end: int,
        allow_emission_negation: bool,
        is_acoustic_defect: bool,
    ) -> bool:
        """Return True if an emission verb ('나오다/나다') negates the defect rather than expected output."""
        if not allow_emission_negation:
            return False
        return not any(
            noun in prev and not (is_acoustic_defect and noun == "소리")
            for prev in window[subj_end:an_idx]
            for noun in _EXPECTED_OUTPUT_NOUNS
        )

    def _is_negator_in_window(
        self,
        window: List[str],
        allow_emission_negation: bool = False,
        defect_token_count: int = 1,
    ) -> bool:
        """Check if any token in the window is a genuine negator, respecting token boundaries and exclusions."""
        subj_end = max(1, min(defect_token_count, len(window)))
        skip_until = -1
        for j, w in enumerate(window):
            if j <= skip_until:
                continue
            w_strip = str(w or "").strip()
            if not w_strip:
                continue

            dn_end = _double_negation_span_end(window, j)
            if dn_end is not None:
                skip_until = dn_end
                continue

            # Explicitly exclude positive/distress words containing negator characters
            if w_strip.startswith(("수없이", "수없는")) or any(p in w_strip for p in _EXCLUDED_NEGATOR_PATTERNS):
                continue

            # Idiom check: '말도 안 됨' / '납득이 안 됨' where '안' follows '말도', '납득이', etc.
            if w_strip == "안":
                if j > 0 and window[j - 1] in ("말도", "말이", "납득이", "납득", "이해가", "이해"):
                    continue
                # Hearsay contrastive: '안 난다더니', '안 들린다더니', '안 보인다더니', '안 나온다더니', etc.
                if j + 1 < len(window) and (
                    any(window[j + 1].startswith(p) for p in _HEARSAY_CONTRASTIVE_PREFIXES)
                    or _is_hearsay_token(window[j + 1])
                ):
                    continue
                if j + 1 < len(window):
                    nxt = window[j + 1]
                    if any(nxt.startswith(pp) for pp in _POSITIVE_PREDICATE_PREFIXES):
                        continue
                    is_acoustic_defect = self._is_acoustic_emission_context(
                        window, subj_end, nxt, allow_emission_negation
                    )
                    if self._has_causal_or_other_subject(window, j, subj_end, is_acoustic_defect):
                        continue
                    if nxt.startswith(_EMISSION_NA_PREFIXES) or nxt == "남":
                        if self._can_negate_emission_verb(
                            window, j, subj_end, allow_emission_negation, is_acoustic_defect
                        ):
                            return True
                        continue
                    if nxt.startswith(_BECOME_VERBS):
                        prefix_tokens = [tok.lower() for tok in window[:j]]
                        prev_non_adv = ""
                        for tok in reversed(prefix_tokens):
                            if tok not in _NPI_ADVERB_TOKENS:
                                prev_non_adv = tok
                                break
                        has_pure_defect = bool(
                            prev_non_adv
                            and any(dn in prev_non_adv for dn in _PURE_DEFECT_NOUNS)
                        )
                        has_operational = any(
                            (
                                op in tok
                                or (op == "as" and RE_AS_KEYWORD.search(tok) is not None)
                            )
                            for tok in prefix_tokens
                            for op in (*_OPERATIONAL_OR_REMEDIATION_NOUNS, "as")
                        )
                        if has_pure_defect and not has_operational:
                            return True
                    if any(nxt.startswith(mv) for mv in _MALFUNCTION_VERBS):
                        continue
                    if nxt.startswith(_REMEDIATION_REFUSAL_VERBS):
                        continue
                    if nxt.startswith(("하", "해", "함", "했", "합", "받아")):
                        prefix_tokens = [tok.lower() for tok in window[:j]]
                        has_remediation = any(
                            op in tok or (op == "as" and RE_AS_KEYWORD.search(tok) is not None)
                            for tok in prefix_tokens
                            for op in (*_OPERATIONAL_OR_REMEDIATION_NOUNS, "as", "보증", "환불", "점검", "교환", "접수")
                        )
                        if has_remediation:
                            continue
                    return True
                continue

            # Rhetorical and hearsay contrastive exclusions: '없기는 개뿔', '없기는커녕', '없다더니', '없다는데', ...
            if w_strip.startswith(_EOPDA_HEARSAY_CONTRASTIVE_PREFIXES) or (
                "없" in w_strip and _is_hearsay_token(w_strip)
            ):
                continue
            if w_strip == "없을" and j + 1 < len(window) and window[j + 1].startswith("줄"):
                continue
            if w_strip.startswith("없") and j > 0 and window[j - 1] in _SPACED_EOPDA_SUBJECTS:
                continue
            if w_strip.startswith("없이") and j > 0 and window[j - 1] == "수":
                continue
            if w_strip.startswith("없") and j + 1 < len(window) and window[j + 1] in _EOPDA_CONTRASTIVE_FOLLOWERS:
                continue

            # Double-negation / persistent defect: '안 없어지고', '안없어지고', '안 없어져요', '없어지지 않고', '없어지지않고'
            if "안없어" in w_strip or "못없어" in w_strip:
                continue
            if w_strip.startswith(("없어지", "없어져", "없어졌", "없어진")) or "없어지" in w_strip or "없어졌" in w_strip:
                if j > 0 and window[j - 1] == "안":
                    continue
                if "커녕" in w_strip or (j + 1 < len(window) and window[j + 1] in _EOPDA_CONTRASTIVE_FOLLOWERS):
                    continue
                if any(p in w_strip for p in ("지않", "질않", "진않", "도않", "지못", "질못")):
                    continue
                if j + 1 < len(window) and any(
                    window[j + 1].startswith(p) for p in ("않", "못", "안")
                ):
                    continue

            # Guard double-negated existence: '없지 않아요', '없지는 않아요', '없진 않네요', '없지도 않다', '없지않아요'
            dn_eop_tail = _skip_npi_adverbs(window, j + 1)
            if (
                any(
                    p in w_strip
                    for p in (
                        "없지않", "없진않", "없질않", "없지는않", "없지도않",
                        "없지못", "없진못", "없질못", "없지는못", "없지도못",
                    )
                )
                or (
                    w_strip.endswith(("없지", "없지는", "없진", "없지도", "없질"))
                    and dn_eop_tail < len(window)
                    and window[dn_eop_tail].startswith(("않", "못"))
                )
            ):
                continue

            # 1. Any inflection of '없다' (standalone or attached, e.g. 없다, 단차없습니다, 결함없는)
            if w_strip.startswith("없"):
                return True
            m_eopda = _RE_ATTACHED_EOPDA.search(w_strip)
            if m_eopda is not None:
                eop_tail = w_strip[m_eopda.start():]
                if (
                    not eop_tail.startswith(_EOPDA_HEARSAY_CONTRASTIVE_PREFIXES)
                    and not (
                        j + 1 < len(window) and window[j + 1] in _EOPDA_CONTRASTIVE_FOLLOWERS
                    )
                ):
                    return True

            # Perception verb negation (e.g. 안들림, 안보임, 안느껴짐, 안남, 안나요, 안나옴)
            # Exclude '안나감/안나가...' (won't move/accelerate) and hearsay forms.
            if (
                w_strip.startswith("안")
                and not w_strip.startswith(("안나가", "안나감", "안나간", "안나갔"))
                and not _is_hearsay_token(w_strip)
                and (
                    w_strip.startswith((
                        "안들려", "안들림", "안들리", "안들렸", "안들음",
                        "안들린", "안들립", "안보", "안느껴", "안느낀", "안느낍",
                    ))
                    or w_strip.startswith(_UNSPACED_AN_NA_PERCEPTION)
                )
            ):
                is_acoustic_defect = self._is_acoustic_emission_context(
                    window, subj_end, w_strip[1:], allow_emission_negation
                )
                if self._has_causal_or_other_subject(window, j, subj_end, is_acoustic_defect):
                    continue
                if w_strip.startswith(_UNSPACED_AN_NA_PERCEPTION):
                    if self._can_negate_emission_verb(
                        window, j, subj_end, allow_emission_negation, is_acoustic_defect
                    ):
                        return True
                    continue
                return True

            # 2. Perception-only negation for standalone '못' (avoid inverting functional failures like '문 못 열고')
            if w_strip == "못":
                if j + 1 < len(window) and window[j + 1].startswith(
                    ("느끼", "느껴", "느꼈", "느낌", "듣", "들었", "들려", "들림", "들음", "보", "봤", "봄", "겪")
                ):
                    return True
                continue

            # 2b. Korean '-지 않다' / '-지않다' negation with operational malfunction protection
            ji_stem: Optional[str] = None
            if w_strip.startswith("않") and j > 0:
                prev_idx = j - 1
                while prev_idx >= 0 and str(window[prev_idx] or "").strip().lower() in _NPI_ADVERB_TOKENS:
                    prev_idx -= 1
                if prev_idx >= 0:
                    prev_tok = window[prev_idx]
                    for suf in ("지는", "지도", "지", "질", "진"):
                        if prev_tok.endswith(suf):
                            ji_stem = prev_tok[:-len(suf)]
                            break
            else:
                for marker in ("지는않", "지도않", "지않", "질않", "진않"):
                    m_idx = w_strip.find(marker)
                    if m_idx > 0:
                        ji_stem = w_strip[:m_idx]
                        break

            if ji_stem:
                if not _is_hearsay_token(w_strip) and self._is_defect_negating_ji_stem(
                    ji_stem,
                    window[:j],
                    allow_emission_negation=allow_emission_negation,
                    defect_token_count=subj_end,
                ):
                    return True
                if w_strip.startswith("않"):
                    continue

            # 3. Multi-character negators from NEGATORS with boundary guards
            for neg in _MULTI_CHAR_NEGATORS:
                if neg == "아니":
                    if "아니" in w_strip and "아니라" not in w_strip and "아니나" not in w_strip:
                        return True
                elif neg == "안함":
                    if w_strip == "안함":
                        if j == 0 or (
                            not any(p in window[j - 1].lower() for p in _ANHAM_OPERATIONAL_PREFIXES)
                            and RE_AS_KEYWORD.search(window[j - 1].lower()) is None
                        ):
                            return True
                    elif (
                        w_strip.endswith("안함")
                        and not any(p in w_strip.lower() for p in _ANHAM_OPERATIONAL_PREFIXES)
                        and RE_AS_KEYWORD.search(w_strip.lower()) is None
                    ):
                        return True
                elif neg in w_strip:
                    return True

        return False

    @staticmethod
    def _is_defect_negating_ji_stem(
        stem: str,
        window_prefix: List[str],
        allow_emission_negation: bool = False,
        defect_token_count: int = 1,
    ) -> bool:
        """Return True if a '-지' verb stem before '않' negates a defect rather than an operation."""
        if not stem or "없어지" in stem:
            return False
        if stem in _DEFECT_NEGATABLE_JI_EXACT_STEMS or stem.endswith(_DEFECT_NEGATABLE_JI_SUFFIX_STEMS):
            return True
        if any(stem.endswith(dn + v) for dn in _PURE_DEFECT_NOUNS for v in ("있", "들리", "보이", "느껴지")):
            return True
        if allow_emission_negation and (
            stem in ("나", "나오")
            or any(stem.endswith(dn + s) for dn in _PURE_DEFECT_NOUNS for s in ("나", "나오"))
        ):
            subj_end = max(1, min(defect_token_count, len(window_prefix)))
            is_acoustic_defect = any(
                ac in tok.lower()
                for tok in window_prefix[:subj_end]
                for ac in _ACOUSTIC_EMISSION_DEFECTS
            )
            if not any(
                noun in prev and not (is_acoustic_defect and noun == "소리")
                for prev in window_prefix[subj_end:]
                for noun in _EXPECTED_OUTPUT_NOUNS
            ):
                return True
        if stem.endswith(_PASSIVE_OCCURRENCE_JI_SUFFIX_STEMS):
            prefix_lower = [tok.lower() for tok in window_prefix]
            has_remediation = any(
                op in tok or (op == "as" and RE_AS_KEYWORD.search(tok) is not None)
                for tok in prefix_lower
                for op in ("수리", "조치", "처리", "개선", "해결", "교체", "입고", "대차", "보증", "as")
            )
            if not has_remediation:
                return True
        if stem == "되" or any(stem.endswith(dn + "되") for dn in _PURE_DEFECT_NOUNS):
            prefix_lower = [tok.lower() for tok in window_prefix]
            has_pure_defect = any(dn in tok for tok in prefix_lower for dn in _PURE_DEFECT_NOUNS)
            has_operational = any(
                op in tok or (op == "as" and RE_AS_KEYWORD.search(tok) is not None)
                for tok in prefix_lower
                for op in (*_OPERATIONAL_OR_REMEDIATION_NOUNS, "as")
            )
            if has_pure_defect and not has_operational:
                return True
        return False

    @staticmethod
    def _is_uninflected_occurrence_noun(tok: str) -> bool:
        """Return True if tok is an uninflected occurrence noun ('발생', '시작', '폭발') with optional particle."""
        uninflected_roots = ("발생", "시작", "폭발")
        return tok in uninflected_roots or any(
            tok == root + particle
            for root in uninflected_roots
            for particle in ("이", "가", "은", "는", "도", "만")
        )

    @staticmethod
    def _resolve_trailing_tokens(tokens: List[str], next_idx: int, tok: str) -> Tuple[str, str]:
        """Advance past NPI adverbs for occurrence tokens and return (next_tok, after_next_tok)."""
        if (
            DefectClassifier._is_uninflected_occurrence_noun(tok)
            or tok in _SIMHAN_NOMINALIZED_TOKENS
            or tok.endswith(("지", "질", "진", "지는", "지도"))
        ):
            next_idx = _skip_npi_adverbs(tokens, next_idx)
        next_tok = tokens[next_idx] if next_idx < len(tokens) else ""
        after_idx = next_idx + 1
        if tok == "심한" and next_tok in _DOUBLE_NEGATION_NOUNS:
            after_idx = _skip_npi_adverbs(tokens, after_idx)
        after_next_tok = tokens[after_idx] if after_idx < len(tokens) else ""
        return next_tok, after_next_tok

    @staticmethod
    def _is_copula_negator_token(tok: str) -> bool:
        """Return True if tok is a genuine copula negator ('아님', '아니...', '아닙니다') excluding hearsay/contrastive."""
        return (
            bool(tok)
            and _is_copula_neg_tail(tok)
            and not _is_hearsay_token(tok)
            and not tok.startswith(("아니라", "아니나"))
        )

    @staticmethod
    def _is_trailing_negated_occurrence(tok: str, next_tok: str, after_next_tok: str = "") -> bool:
        """Return True if an affirmative token/suffix is immediately negated by next_tok."""
        if (
            tok.startswith("심한")
            and any(
                p in tok
                for p in ("건아니", "게아니", "건아님", "게아님", "건아냐", "게아냐", "건아닙니다", "게아닙니다")
            )
            and not _is_hearsay_token(tok)
            and "아니라" not in tok
            and "아니나" not in tok
        ):
            return True
        if not next_tok:
            return False
        if tok in _SIMHAN_NOMINALIZED_TOKENS and DefectClassifier._is_copula_negator_token(next_tok):
            return True
        if tok == "심한" and (
            (next_tok in _DOUBLE_NEGATION_NOUNS and DefectClassifier._is_copula_negator_token(after_next_tok))
            or (
                next_tok.startswith(("건아니", "게아니", "건아님", "게아님", "건아냐", "게아냐", "건아닙니다", "게아닙니다"))
                and not _is_hearsay_token(next_tok)
                and not next_tok.startswith(("건아니라", "게아니라", "건아니나", "게아니나"))
            )
        ):
            return True
        if tok.endswith(("지", "질", "진", "지는", "지도")) and next_tok.startswith(("않", "못", "안")):
            return True
        if DefectClassifier._is_uninflected_occurrence_noun(tok):
            if (
                next_tok in ("안", "못")
                or next_tok.startswith((
                    "않", "못하", "못함", "못해", "못했", "못되", "못됨", "못돼",
                    "안하", "안함", "안해", "안했", "안되", "안됨", "안돼", "안나",
                ))
            ):
                return True
            if (
                next_tok.startswith(("없", "아님", "아니"))
                and not _is_hearsay_token(next_tok)
                and not next_tok.startswith((
                    "없기는", "없긴", "없어지", "없어져", "없어졌", "없어진",
                    "아니라", "아니나",
                ))
                and not any(p in next_tok for p in _DN_ATTACHED_EOPNEUN_PATTERNS)
                and not any(
                    p in next_tok
                    for p in (
                        "없지않", "없진않", "없질않", "없지는않", "없지도않",
                        "없지못", "없진못", "없질못", "없지는못", "없지도못",
                    )
                )
                and not (
                    next_tok.endswith(("없지", "없지는", "없진", "없지도", "없질"))
                    and after_next_tok.startswith(("않", "못"))
                )
                and not (
                    (next_tok.endswith("없는") or next_tok.endswith(_EOPNEUN_DN_TOKENS))
                    and (
                        after_next_tok.startswith(("아니", "아님"))
                        or after_next_tok in _DOUBLE_NEGATION_NOUNS
                    )
                )
            ):
                return True
        return False

    @staticmethod
    def _has_affirmative_occurrence(
        tokens: List[str],
        tok_lower: str,
        dw_lower: str,
        after_start: int,
        affirmative_occurrences: Tuple[str, ...],
        check_attached: bool = False,
    ) -> bool:
        """Return True if a defect occurrence is locally affirmed (attached or in trailing tokens)."""
        if check_attached:
            dw_idx = tok_lower.find(dw_lower)
            if dw_idx >= 0:
                suffix = tok_lower[dw_idx + len(dw_lower):]
                is_copula_aff = (
                    suffix in _COPULA_AFFIRMATIVE_EXACT
                    or suffix.startswith(_COPULA_AFFIRMATIVE_PREFIXES)
                )
                if (
                    (suffix.startswith(_ATTACHED_AFFIRMATIVE_SUFFIXES) or is_copula_aff)
                    and not _is_hearsay_token(suffix)
                    and not any(
                        p in suffix
                        for p in (
                            "지않", "지는않", "지도않", "진않", "질않",
                            "지못", "지는못", "지도못", "진못", "질못",
                            "지안", "없",
                        )
                    )
                ):
                    next_tok, after_next_tok = DefectClassifier._resolve_trailing_tokens(
                        tokens, after_start, suffix
                    )
                    if not (
                        is_copula_aff
                        and next_tok.startswith(("아님", "아니"))
                        and not _is_hearsay_token(next_tok)
                    ) and not DefectClassifier._is_trailing_negated_occurrence(
                        suffix, next_tok, after_next_tok
                    ):
                        return True

        after_end = min(len(tokens), after_start + 3)
        for offset, t in enumerate(tokens[after_start:after_end]):
            tok_pos = after_start + offset
            prev_tok = tokens[tok_pos - 1] if tok_pos > 0 else ""
            if (
                (
                    t.startswith("없")
                    and not _is_hearsay_token(t)
                    and not (t.startswith("없이") and prev_tok == "수")
                    and not t.startswith(("없어지", "없어져", "없어졌", "없어진"))
                    and prev_tok not in _SPACED_EOPDA_SUBJECTS
                )
                or t.startswith(_UNSPACED_AN_NA_PERCEPTION)
                or t.startswith((
                    "안들려", "안들림", "안들리", "안들렸", "안들음",
                    "안들린", "안들립", "안보", "안느껴", "안느낀", "안느낍",
                ))
                or t in ("아니", "아님", "아니다", "아닙니다", "아니고", "아니며")
            ):
                break
            if not any(t.startswith(aff) for aff in affirmative_occurrences):
                continue
            if _is_hearsay_token(t):
                continue
            if prev_tok in ("안", "못"):
                continue
            if any(
                p in t
                for p in (
                    "지않", "지는않", "지도않", "진않", "질않",
                    "지못", "지는못", "지도못", "진못", "질못",
                    "지안",
                )
            ):
                continue
            next_tok, after_next_tok = DefectClassifier._resolve_trailing_tokens(
                tokens, tok_pos + 1, t
            )
            if DefectClassifier._is_trailing_negated_occurrence(t, next_tok, after_next_tok):
                continue
            return True
        return False

    def _detect_negated_defects_in_clause(
        self, tokens: List[str], text_str: Optional[str] = None
    ) -> Tuple[Set[str], Set[str]]:
        """Check per-clause defect occurrences and return (negated_terms, affirmed_terms).

        A term is only considered negated in the clause if at least one occurrence is
        negated and no occurrence in the same clause is affirmed/non-negated.
        """
        if not tokens:
            return set(), set()

        if len(tokens) > 500:
            tokens = tokens[:500]

        if text_str is None:
            text_str = " ".join(tokens)
        text_lower = text_str.lower()
        tokens_lower = [t.lower() for t in tokens]

        negated: Set[str] = set()
        affirmed: Set[str] = set()
        non_negatable_terms = {"깜빡이", "v2l", "dsm", "mcu", "tcam", "hud", "아이오닉", "이븨", "이브이", "모델와이"}
        affirmative_occurrences = (
            *_ATTACHED_AFFIRMATIVE_SUFFIXES,
            "발생해", "발생함", "발생했다", "발생했", "나타나", "나타남", "나타났다", "나타났",
            "시작", "시작됨", "개심함", "개판", "난리", "오지", "폭발",
        )

        for dw in _SINGLE_PART_DEFECT_TERMS:
            dw_lower = dw.lower()
            if dw_lower in non_negatable_terms or dw_lower not in text_lower:
                continue
            saw_negated = False
            saw_affirmed = False
            for i, tok_lower in enumerate(tokens_lower):
                if dw_lower == "하자":
                    if _RE_DEFECT_HAJA.search(tok_lower) is None:
                        continue
                elif dw_lower == "고장":
                    if _RE_DEFECT_GOJANG.search(tok_lower) is None:
                        continue
                elif dw_lower == "전손":
                    if _RE_JEONSON.search(tok_lower) is None:
                        continue
                elif dw_lower == "티캠":
                    if _RE_TCAM_KO.search(tok_lower) is None:
                        continue
                elif dw_lower == "iccu":
                    if _RE_BOUNDED_ICCU.search(tok_lower) is None:
                        continue
                elif dw_lower == "메기":
                    if _RE_MEGI.search(tok_lower) is None:
                        continue
                elif dw_lower == "밥솥":
                    if "밥솥" not in tok_lower:
                        continue
                    if _RE_RICE_COOKER_APP.search(text_str) is not None and not any(
                        cue in text_str for cue in _RICE_COOKER_ACOUSTIC_CUES
                    ):
                        continue
                elif dw_lower == "이음":
                    if "이음새" in tok_lower or not (dw_lower in tok_lower or tok_lower.startswith(dw_lower)):
                        continue
                elif dw_lower == "이상":
                    if not (dw_lower in tok_lower or tok_lower.startswith(dw_lower)):
                        continue
                    if any(ch.isdigit() for ch in tok_lower) or tok_lower.startswith(("더이상", "그이상", "이이상")):
                        continue
                    if i > 0 and (
                        tokens_lower[i - 1] in ("더", "그", "이")
                        or any(ch.isdigit() for ch in tokens_lower[i - 1])
                    ):
                        continue
                elif not (dw_lower in tok_lower or tok_lower.startswith(dw_lower)):
                    continue

                if self._has_affirmative_occurrence(
                    tokens, tok_lower, dw_lower, i + 1, affirmative_occurrences, check_attached=True
                ):
                    saw_affirmed = True
                    continue
                window = _slice_forward_negation_window(tokens, i, i + 1, i + 5)
                if self._is_negator_in_window(window, allow_emission_negation=(dw_lower in _SYMPTOM_EMISSION_DEFECTS)):
                    saw_negated = True

            if saw_negated and not saw_affirmed:
                negated.add(dw)
            if saw_affirmed:
                affirmed.add(dw)

        for parts, dw in _MULTI_PART_DEFECT_TERMS:
            dw_lower = dw.lower()
            parts_lower = tuple(p.lower() for p in parts)
            if dw_lower in non_negatable_terms or parts_lower[0] not in text_lower:
                continue
            m = len(parts_lower)
            saw_negated = False
            saw_affirmed = False
            for i in range(len(tokens_lower) - m + 1):
                if (tokens_lower[i] == parts_lower[0] or parts_lower[0] in tokens_lower[i]) and all(
                    tokens_lower[i + k].startswith(parts_lower[k]) or parts_lower[k] in tokens_lower[i + k]
                    for k in range(1, m)
                ):
                    if self._has_affirmative_occurrence(
                        tokens,
                        tokens_lower[i + m - 1],
                        parts_lower[-1],
                        i + m,
                        affirmative_occurrences,
                        check_attached=True,
                    ):
                        saw_affirmed = True
                        continue
                    window = _slice_forward_negation_window(tokens, i, i + m, i + m + 5)
                    if self._is_negator_in_window(
                        window,
                        allow_emission_negation=(dw_lower in _SYMPTOM_EMISSION_DEFECTS),
                        defect_token_count=m,
                    ):
                        saw_negated = True

            if saw_negated and not saw_affirmed:
                negated.add(dw)
            if saw_affirmed:
                affirmed.add(dw)

        return negated, affirmed

    def _detect_negated_defects(self, tokens: List[str], text_str: Optional[str] = None) -> List[str]:
        """Check if defect terms are negated by following negators."""
        negated, _ = self._detect_negated_defects_in_clause(tokens, text_str=text_str)
        return list(negated)

    @staticmethod
    def _is_negative_word_negated_in_clause(neg_word: str, clause_tokens: List[str]) -> bool:
        """Return True if a negative lexicon word (e.g. '심각', '후회', '사고') is locally negated across all occurrences."""
        if not clause_tokens:
            return False
        n_toks = len(clause_tokens)
        saw_negated = False
        saw_unnegated = False
        for idx, tok in enumerate(clause_tokens):
            if neg_word not in tok:
                continue
            if neg_word == "하자" and _RE_DEFECT_HAJA.search(tok) is None:
                continue
            if neg_word == "고장" and _RE_DEFECT_GOJANG.search(tok) is None:
                continue
            if neg_word == "이음" and _RE_DEFECT_IEUM.search(tok) is None:
                continue
            if _is_hearsay_token(tok):
                continue
            if (
                _double_negation_span_end(clause_tokens, idx) is not None
                or (
                    idx > 0
                    and clause_tokens[idx - 1] == "안"
                    and _double_negation_span_end(clause_tokens, idx - 1) is not None
                )
            ):
                saw_unnegated = True
                continue
            tok_negated = False
            if (
                idx >= 3
                and clause_tokens[idx - 1] in (*_DOUBLE_NEGATION_NOUNS, "거")
                and clause_tokens[idx - 2].startswith("없")
                and neg_word in clause_tokens[idx - 3]
            ):
                tok_negated = True
            _persistent_ji_stems = (
                "없지", "없진", "없질", "없지는", "없지도",
                "없어지지", "없어지진", "없어지질", "없어지지는", "없어지지도",
                "사라지지", "사라지진", "사라지질", "사라지지는", "사라지지도",
                "고쳐지지", "고쳐지진", "고쳐지질", "고쳐지지는", "고쳐지지도",
                "해결되지", "해결되진", "해결되질", "해결되지는", "해결되지도",
                "수리되지", "조치되지", "개선되지",
            )
            if not tok_negated and (
                tok.endswith(("안함", "아님"))
                or (
                    ("지않" in tok or "지안" in tok)
                    and not any(
                        p in tok
                        for p in (
                            "없지않", "없진않", "없질않", "없지는않", "없지도않", "없지안",
                            "없어지지않", "사라지지않", "고쳐지지않", "해결되지않",
                            "수리되지않", "조치되지않", "개선되지않",
                        )
                    )
                )
            ):
                tok_negated = True
            if not tok_negated:
                nw_pos = tok.find(neg_word)
                if nw_pos >= 0:
                    suf = tok[nw_pos + len(neg_word):]
                    if (
                        (suf.startswith("없") or _RE_ATTACHED_EOPDA.search(suf))
                        and not suf.startswith(("없어지", "없어져", "없어졌", "없어진"))
                        and not any(p in suf for p in ("없지않", "없진않", "없질않", "없지는않", "없지도않"))
                    ):
                        eop_after_idx = _skip_npi_adverbs(clause_tokens, idx + 1)
                        nxt_after = clause_tokens[eop_after_idx] if eop_after_idx < n_toks else ""
                        if not (
                            suf.endswith(("없지", "없지는", "없진", "없지도", "없질"))
                            and nxt_after.startswith(("않", "못"))
                        ):
                            tok_negated = True
            if (
                not tok_negated
                and idx > 0
                and clause_tokens[idx - 1] == "안"
                and not (
                    (tok == neg_word and neg_word in _NOUN_ONLY_NEGATIVE_LEXICON)
                    or any(tok == neg_word + p for p in _NOUN_CASE_PARTICLES)
                )
            ):
                tok_negated = True
            if not tok_negated and idx + 1 < n_toks:
                nxt = clause_tokens[idx + 1]
                check_pos = _skip_npi_adverbs(clause_tokens, idx + 1)
                cand = clause_tokens[check_pos] if check_pos < n_toks else ""
                cand_after = clause_tokens[check_pos + 1] if check_pos + 1 < n_toks else ""
                if DefectClassifier._is_copula_negator_token(nxt):
                    tok_negated = True
                elif (
                    tok.endswith(("지", "질", "진", "지는", "지도"))
                    and not tok.endswith(_persistent_ji_stems)
                    and (
                        nxt in ("안", "아님")
                        or (nxt.startswith("않") and not _is_hearsay_token(nxt))
                        or DefectClassifier._is_copula_negator_token(nxt)
                    )
                ):
                    tok_negated = True
                elif (
                    nxt.endswith(("지", "질", "진", "지는", "지도"))
                    and idx + 2 < n_toks
                    and clause_tokens[idx + 2].startswith(("않", "못"))
                    and not _is_hearsay_token(clause_tokens[idx + 2])
                ):
                    ji_stem = ""
                    for suf in ("지는", "지도", "지", "질", "진"):
                        if nxt.endswith(suf):
                            ji_stem = nxt[:-len(suf)]
                            break
                    if ji_stem and DefectClassifier._is_defect_negating_ji_stem(
                        ji_stem,
                        [tok],
                        allow_emission_negation=(neg_word in _SYMPTOM_EMISSION_DEFECTS),
                    ):
                        tok_negated = True
                elif any(marker in nxt for marker in ("지않", "질않", "진않")) and not _is_hearsay_token(nxt):
                    ji_stem = ""
                    for marker in ("지않", "질않", "진않"):
                        m_idx = nxt.find(marker)
                        if m_idx > 0:
                            ji_stem = nxt[:m_idx]
                            break
                    if ji_stem and DefectClassifier._is_defect_negating_ji_stem(
                        ji_stem,
                        [tok],
                        allow_emission_negation=(neg_word in _SYMPTOM_EMISSION_DEFECTS),
                    ):
                        tok_negated = True
                elif (
                    idx + 2 < n_toks
                    and nxt in _DOUBLE_NEGATION_NOUNS
                    and DefectClassifier._is_copula_negator_token(clause_tokens[idx + 2])
                ):
                    tok_negated = True
                elif (
                    cand == "안"
                    and cand_after
                    and _double_negation_span_end(clause_tokens, check_pos) is None
                    and not tok.endswith(("해서", "하고", "하니", "니까", "는데", "은데", "지만", "이라"))
                    and not any(cm in tok for cm in _CAUSAL_CONSEQUENCE_MARKERS)
                    and not cand_after.startswith(("나가", "나감", "나간", "나갔"))
                    and cand_after.startswith((
                        "하", "해", "함", "했", "합",
                        "되", "됨", "돼", "됐",
                        "나", "남", "났", "난",
                        "생기", "생겼", "생겨", "생김",
                    ))
                ):
                    tok_negated = True
                elif check_pos > idx + 1 and DefectClassifier._is_copula_negator_token(cand):
                    tok_negated = True
                elif (
                    cand.startswith("없")
                    and not _is_hearsay_token(cand)
                    and not cand.startswith(_EOPDA_HEARSAY_CONTRASTIVE_PREFIXES)
                    and not cand.startswith(("없어지", "없어져", "없어졌", "없어진"))
                    and not (cand == "없을" and cand_after.startswith("줄"))
                    and not (cand_after in _EOPDA_CONTRASTIVE_FOLLOWERS[:4])
                    and not any(p in cand for p in ("없지않", "없진않", "없질않", "없지는않", "없지도않"))
                    and _double_negation_span_end(clause_tokens, check_pos) is None
                    and not (
                        cand.endswith(("없지", "없지는", "없진", "없지도", "없질"))
                        and cand_after.startswith(("않", "못"))
                    )
                ):
                    tok_negated = True
            if tok_negated:
                saw_negated = True
            else:
                saw_unnegated = True
        return saw_negated and not saw_unnegated

    @staticmethod
    def _is_positive_negated_in_clause(pos_word: str, clause_tokens: List[str]) -> bool:
        """Return True if a positive lexicon term is locally negated (e.g. '훌륭하지 않다', '안 좋다', '불만족', '비추천')."""
        if not clause_tokens:
            return False
        n_toks = len(clause_tokens)
        for idx, tok in enumerate(clause_tokens):
            if pos_word not in tok:
                continue
            has_neg_prefix = (
                tok.startswith(("불" + pos_word, "비" + pos_word, "안" + pos_word, "못" + pos_word))
                or (pos_word.startswith("좋") and tok.startswith("안좋"))
            )
            if has_neg_prefix:
                # Double negation of a negative-prefixed positive (e.g. '불편하지 않아요') stays positive
                if "지않" in tok or "지못" in tok:
                    continue
                if tok.endswith(("지", "질", "진", "지는", "지도")):
                    tail_idx = _skip_npi_adverbs(clause_tokens, idx + 1)
                    if tail_idx < n_toks and clause_tokens[tail_idx].startswith(("않", "못")):
                        continue
                if idx + 1 < n_toks and clause_tokens[idx + 1] in _DOUBLE_NEGATION_NOUNS:
                    tail_idx = _skip_npi_adverbs(clause_tokens, idx + 2)
                    if tail_idx < n_toks and DefectClassifier._is_copula_negator_token(clause_tokens[tail_idx]):
                        continue
                return True
            if idx > 0 and clause_tokens[idx - 1] == "안" and _double_negation_span_end(clause_tokens, idx - 1) is not None:
                continue
            if "지않" in tok or "지못" in tok:
                return True
            if idx > 0 and clause_tokens[idx - 1] in ("안", "못"):
                return True
            if tok.endswith(("안함", "못함", "안됨", "아님")):
                return True
            if tok != "최고" and tok.endswith(_POSITIVE_CLAUSE_LINKING_ENDINGS):
                continue
            check_pos = _skip_npi_adverbs(clause_tokens, idx + 1)
            if check_pos < n_toks:
                cand = clause_tokens[check_pos]
                if tok.endswith(("지", "질", "진", "지는", "지도")) and (
                    cand.startswith(("않", "못")) or DefectClassifier._is_copula_negator_token(cand)
                ):
                    return True
            for offset, nxt in enumerate(clause_tokens[idx + 1:idx + 3]):
                if nxt != "최고" and nxt.endswith(_POSITIVE_CLAUSE_LINKING_ENDINGS):
                    if offset == 0 and tok.endswith(("지", "질", "진", "지는", "지도")) and nxt.startswith(("않", "못")):
                        return True
                    if offset == 0 and DefectClassifier._is_copula_negator_token(nxt):
                        return True
                    break
                if offset == 0:
                    if nxt in ("안", "못") or nxt.startswith(("않", "못")) or DefectClassifier._is_copula_negator_token(nxt):
                        return True
                    if nxt in _DOUBLE_NEGATION_NOUNS:
                        dn_tail_idx = _skip_npi_adverbs(clause_tokens, idx + 2)
                        if dn_tail_idx < n_toks and DefectClassifier._is_copula_negator_token(clause_tokens[dn_tail_idx]):
                            return True
                else:
                    prev_nxt = clause_tokens[idx + 1]
                    if prev_nxt.endswith(("지", "질", "진", "지는", "지도")) and nxt.startswith(("않", "못")):
                        return True
                    if DefectClassifier._is_copula_negator_token(nxt):
                        return True
        return False

    def _expand_clauses_with_truncation(
        self, clauses: List[str], max_clauses: int = 1000
    ) -> Tuple[List[str], bool]:
        """Split clauses at mid-clause concessive connectives and report whether max_clauses capped expansion."""
        expanded_clauses: List[str] = []
        was_truncated = False
        sorted_concs = (
            self._sorted_concessives
            if len(self.concessives) == len(self._sorted_concessives)
            else tuple(sorted(self.concessives, key=len, reverse=True))
        )
        for c_idx, raw_c in enumerate(clauses):
            c = str(raw_c or "").strip()
            if not c:
                continue
            while c:
                if len(expanded_clauses) >= max_clauses:
                    was_truncated = True
                    break
                best_end_idx = -1
                best_pos = len(c) + 1
                for conc in sorted_concs:
                    if conc == "한데":
                        m_conc = _RE_CONCESSIVE_HANDE.search(c)
                        idx = m_conc.start() if m_conc is not None else -1
                    else:
                        idx = c.find(conc)
                    if idx > 0:
                        end_idx = idx + len(conc)
                        if c[end_idx:].strip() and (idx < best_pos or (idx == best_pos and end_idx > best_end_idx)):
                            best_pos = idx
                            best_end_idx = end_idx
                m_att = _RE_ATTACHED_CONCESSIVE.search(c)
                if m_att is not None:
                    matched_tok = m_att.group(0)
                    att_idx = m_att.start()
                    att_end = m_att.end()
                    allow_here = att_idx > 0 or matched_tok not in self.concessives
                    if allow_here and c[att_end:].strip() and (
                        att_idx < best_pos or (att_idx == best_pos and att_end > best_end_idx)
                    ):
                        best_pos = att_idx
                        best_end_idx = att_end
                if best_end_idx != -1:
                    expanded_clauses.append(c[:best_end_idx].strip())
                    c = c[best_end_idx:].strip()
                else:
                    expanded_clauses.append(c)
                    break
            if len(expanded_clauses) >= max_clauses:
                if not was_truncated and any(str(rc or "").strip() for rc in clauses[c_idx + 1 :]):
                    was_truncated = True
                break
        return expanded_clauses, was_truncated

    def _expand_clauses(self, clauses: List[str]) -> List[str]:
        """Split clauses at mid-clause concessive connectives when trailing text exists."""
        expanded, _ = self._expand_clauses_with_truncation(clauses, max_clauses=1000)
        return expanded

    def _calculate_polarity(
        self,
        clauses: List[str],
        is_sarcastic: bool,
        negated_defects: List[str],
        text_str: Optional[str] = None,
        slang_matches: Optional[List[SlangEntry]] = None,
        clause_negated_list: Optional[List[Set[str]]] = None,
        expanded_clauses: Optional[List[str]] = None,
    ) -> Tuple[float, List[str]]:
        """Calculate weighted polarity across clauses."""
        if is_sarcastic:
            return -0.95, ["sarcasm_inversion"]

        total_score = 0.0
        total_weight = 0.0
        matched_terms: List[str] = []
        scored_items: List[Tuple[bool, float, float]] = []  # (is_negated_defect_item, polarity, weight)
        has_unnegated_defect = False
        has_unnegated_positive = False

        # Pre-filter lexicon entries once at document level so per-clause scans only check relevant terms
        if slang_matches is not None:
            matched_slang_terms = {e.term for e in slang_matches}
            doc_slang_pairs = tuple(
                p for p in _SLANG_TERM_LOWER_PAIRS if p[0].term in matched_slang_terms
            )
        elif text_str is not None:
            doc_lower = text_str.lower()
            doc_slang_pairs = tuple(
                p
                for p in _SLANG_TERM_LOWER_PAIRS
                if (p[0].term in ("씰", "밥솥") and p[2] in doc_lower)
                or matches_slang_entry(p[0], text_str, doc_lower, term_lower=p[2])
            )
        else:
            doc_slang_pairs = _SLANG_TERM_LOWER_PAIRS

        if text_str is not None:
            doc_neg_words = tuple(w for w in _SORTED_NEGATIVE_WORDS if w in text_str)
            doc_pos_words = tuple(w for w in _SORTED_POSITIVE_WORDS if w in text_str)
        else:
            doc_neg_words = _SORTED_NEGATIVE_WORDS
            doc_pos_words = _SORTED_POSITIVE_WORDS

        if expanded_clauses is None:
            expanded_clauses = self._expand_clauses(clauses)

        use_clause_negation = (
            clause_negated_list is not None and len(clause_negated_list) == len(expanded_clauses)
        )
        is_post_concessive = False
        non_negatable_lexicon = frozenset({"개뿔", "최악", "식겁", "죽는 줄", "죽을 뻔"})

        for clause_idx, clause in enumerate(expanded_clauses):
            clause = clause.strip()
            if not clause:
                continue

            active_negated = (
                (clause_negated_list[clause_idx] | set(negated_defects))
                if use_clause_negation and clause_negated_list is not None
                else negated_defects
            )

            starts_with_conc = any(clause.startswith(conc) for conc in self.concessives)
            has_conc = (
                starts_with_conc
                or any(
                    (_RE_CONCESSIVE_HANDE.search(clause) is not None) if conc == "한데" else (conc in clause)
                    for conc in self.concessives
                )
                or (_RE_ATTACHED_CONCESSIVE.search(clause) is not None)
            )
            if starts_with_conc:
                is_post_concessive = True

            clause_multiplier = 1.5 if is_post_concessive else 0.5
            clause_lower = clause.lower()
            clause_tokens: Optional[List[str]] = None
            clause_intensifier: Optional[float] = None

            for slang_entry, slang_nfc, slang_lower in doc_slang_pairs:
                term = slang_entry.term
                if slang_lower in ("v2l", "깜빡이", "웨더스트립"):
                    if not _has_feature_malfunction_cue(slang_lower, clause_lower):
                        continue
                if not matches_slang_entry(slang_entry, clause, clause_lower, term_lower=slang_lower):
                    continue

                is_term_negated = any(
                    _matches_negated_defect_term(dw, term)
                    for dw in active_negated
                )
                if is_term_negated:
                    term_polarity = -slang_entry.default_polarity * 0.85
                else:
                    term_polarity = slang_entry.default_polarity
                    if slang_entry.defect_category is not None:
                        has_unnegated_defect = True

                if clause_intensifier is None:
                    clause_intensifier = self._get_intensifier_multiplier(clause)
                weight = slang_entry.severity_weight * clause_multiplier * clause_intensifier
                scored_items.append((is_term_negated, term_polarity, weight))
                matched_terms.append(term)

            if doc_neg_words:
                matched_clause_negs: List[str] = []
                for neg_word in doc_neg_words:
                    if neg_word in clause and not any(neg_word in already for already in matched_clause_negs):
                        if neg_word == "사고" and "사고" not in _RE_SAGO_SIP.sub("", clause):
                            continue
                        if neg_word == "하자" and _RE_DEFECT_HAJA.search(clause) is None:
                            continue
                        if neg_word == "고장" and _RE_DEFECT_GOJANG.search(clause) is None:
                            continue
                        if neg_word == "이음" and _RE_DEFECT_IEUM.search(clause) is None:
                            continue
                        matched_clause_negs.append(neg_word)
                        base_val = NEGATIVE_LEXICON[neg_word]
                        is_negated_word = any(
                            _matches_negated_defect_term(dw, neg_word) for dw in active_negated
                        )
                        if not is_negated_word and neg_word not in non_negatable_lexicon:
                            if clause_tokens is None:
                                clause_tokens = RE_TOKENS.findall(clause)
                            is_negated_word = self._is_negative_word_negated_in_clause(neg_word, clause_tokens)
                        if is_negated_word:
                            term_polarity = 0.70
                        else:
                            term_polarity = base_val
                            has_unnegated_defect = True
                        if clause_intensifier is None:
                            clause_intensifier = self._get_intensifier_multiplier(clause)
                        weight = 2.5 * clause_multiplier * clause_intensifier
                        scored_items.append((is_negated_word, term_polarity, weight))
                        matched_terms.append(neg_word)

            if doc_pos_words:
                matched_clause_pos: List[str] = []
                for pos_word in doc_pos_words:
                    if pos_word in clause and not any(pos_word in already for already in matched_clause_pos):
                        matched_clause_pos.append(pos_word)
                        base_val = POSITIVE_LEXICON[pos_word]
                        if clause_tokens is None:
                            clause_tokens = RE_TOKENS.findall(clause)
                        if self._is_positive_negated_in_clause(pos_word, clause_tokens):
                            term_polarity = -base_val * 0.85
                            has_unnegated_defect = True
                        else:
                            term_polarity = base_val
                            has_unnegated_positive = True
                        weight = 1.5 * clause_multiplier
                        scored_items.append((False, term_polarity, weight))
                        matched_terms.append(pos_word)

            if has_conc and not is_post_concessive:
                is_post_concessive = True

        exclude_negated_dilution = has_unnegated_defect and not has_unnegated_positive
        for is_neg_item, item_pol, item_w in scored_items:
            if exclude_negated_dilution and is_neg_item:
                continue
            total_score += item_pol * item_w
            total_weight += item_w

        if total_weight == 0.0:
            if negated_defects:
                return 0.70, [f"negated_{d}" for d in negated_defects]
            return -0.55, matched_terms

        final_polarity = total_score / total_weight
        clamped_polarity = max(-1.0, min(1.0, final_polarity))
        if clamped_polarity == 0.0:
            clamped_polarity = 0.0
        return clamped_polarity, matched_terms

    def _get_intensifier_multiplier(self, clause: str) -> float:
        """Find the strongest intensifier or diminisher in the clause."""
        best_super = 0.0
        for term, mult in self.super_intensifiers.items():
            if not term:
                continue
            if term == "개":
                if _RE_GAE_INTENSIFIER.search(clause):
                    best_super = max(best_super, mult)
            elif term in clause:
                best_super = max(best_super, mult)
        if best_super > 0.0:
            return best_super

        best_std = 0.0
        for term, mult in self.standard_intensifiers.items():
            if term and term in clause:
                best_std = max(best_std, mult)
        if best_std > 0.0:
            return best_std

        for term, mult in self.diminishers.items():
            if term and term in clause:
                return mult
        return 1.0

    def _filter_actionable_slang(
        self,
        slang_matches: List[SlangEntry],
        text_lower: str,
    ) -> List[SlangEntry]:
        """Exclude neutral feature terms unless accompanied by a malfunction cue."""
        cue_cache: Dict[str, bool] = {}
        filtered: List[SlangEntry] = []
        for entry in slang_matches:
            term_lower = entry.term.lower()
            if term_lower in ("v2l", "깜빡이", "웨더스트립"):
                cue_key = "웨더스트립" if term_lower == "웨더스트립" else "default"
                has_cue = cue_cache.get(cue_key)
                if has_cue is None:
                    has_cue = _has_feature_malfunction_cue(term_lower, text_lower)
                    cue_cache[cue_key] = has_cue
                if not has_cue:
                    continue
            filtered.append(entry)
        return filtered

    @staticmethod
    def _is_phrase_negated(phrase: str, neg_list: List[str]) -> bool:
        """Return True if a compound phrase or category keyword is covered by negated_defects."""
        if not neg_list:
            return False
        p_low = phrase.lower()
        for dw in neg_list:
            dw_low = dw.lower()
            if _matches_negated_defect_term(dw, phrase):
                return True
            if dw_low not in ("문제", "이상") and len(dw_low) >= 2 and dw_low in p_low:
                return True
        return False

    _CATEGORY_SYMPTOM_KEYWORDS: FrozenSet[str] = frozenset({
        "방전", "열폭주", "화재",
        "급발진", "피쉬테일", "롤백", "밀림", "거북이", "고래소리", "회생제동 멀미",
        "단차", "누수", "잡소리", "찌걱", "풍절음", "소음",
        "블랙아웃", "먹통", "재부팅",
        "전손", "통교체", "감가", "감가상각", "손해",
    })
    _NEUTRAL_COMPONENT_COMPOUNDS: FrozenSet[str] = frozenset({
        "iccu", "bms", "tcam", "티캠", "전원공급장치",
    })

    @staticmethod
    def _has_unnegated_operational_malfunction(text_str: str) -> bool:
        """Return True if text_str contains an operational malfunction predicate not followed by '-지 않다'."""
        for m in _RE_OPERATIONAL_MALFUNCTION.finditer(text_str):
            tail = text_str[m.end():m.end() + 8]
            if not re.match(r"^(?:지|질|진|지는|지도)\s*않", tail):
                return True
        return False

    def _category_has_unnegated_defect(
        self,
        text_str: str,
        category: str,
        slang_matches: List[SlangEntry],
        negated_defects: Optional[List[str]],
    ) -> bool:
        """Return True if category has at least one un-negated slang, compound, or keyword signal."""
        neg_list = negated_defects or []
        text_lower = text_str.lower()
        actionable_slang = self._filter_actionable_slang(slang_matches, text_lower)
        for e in actionable_slang:
            if e.defect_category == category and not any(
                _matches_negated_defect_term(dw, e.term) for dw in neg_list
            ):
                return True

        has_op_malfunction = self._has_unnegated_operational_malfunction(text_str) if neg_list else False
        covered_starts: List[int] = []
        covered_ends: List[int] = []
        for phrase in _SORTED_COMPOUND_RULES.get(category, ()):
            spans = _find_compound_match_spans(phrase, text_lower)
            if not spans:
                continue
            if not _record_fresh_compound_spans(spans, covered_starts, covered_ends):
                continue
            if neg_list and phrase in self._NEUTRAL_COMPONENT_COMPOUNDS and not has_op_malfunction:
                continue
            if not self._is_phrase_negated(phrase, neg_list):
                return True

        has_neutral_kw = False
        for kw in CATEGORY_KEYWORD_MAP.get(category, ()):
            if not matches_category_keyword(category, kw, text_lower):
                continue
            if self._is_phrase_negated(kw, neg_list):
                continue
            if not neg_list or kw.lower() in self._CATEGORY_SYMPTOM_KEYWORDS:
                return True
            has_neutral_kw = True
        if has_neutral_kw and has_op_malfunction:
            return True
        return False

    # -----------------------------------------------------------------
    # STAGE 4: Defect Actionability Gate & 5-Pillar Classification
    # -----------------------------------------------------------------
    def classify_defect_category(
        self,
        text: Any,
        slang_matches: Optional[List[SlangEntry]] = None,
        _pre_sanitized: bool = False,
        negated_defects: Optional[List[str]] = None,
    ) -> str:
        """Assign one of the 5 canonical categories with high-precision compound rules and priority resolution."""
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        if not text_str:
            return "BUILD_QUALITY"

        slang_matches = slang_matches if slang_matches is not None else find_matching_slang(text_str)
        neg_list = negated_defects or []
        text_lower = text_str.lower()
        actionable_slang = self._filter_actionable_slang(slang_matches, text_lower)

        def _score_categories(exclude_negated: bool) -> Dict[str, float]:
            category_scores: Dict[str, float] = {cat: 0.0 for cat in CANONICAL_CATEGORIES}
            suppress_software_meoktong = False
            suppress_build_noise = False
            suppress_build_leak = False

            # 1. High-precision compound defect rules using pre-sorted phrases with span subsumption
            for cat, phrases in _SORTED_COMPOUND_RULES.items():
                covered_starts: List[int] = []
                covered_ends: List[int] = []
                for phrase in phrases:
                    if cat == "BUILD_QUALITY" and phrase == "누수" and suppress_build_leak:
                        continue
                    spans = _find_compound_match_spans(phrase, text_lower)
                    if not spans:
                        continue
                    if not _record_fresh_compound_spans(spans, covered_starts, covered_ends):
                        continue
                    if exclude_negated and self._is_phrase_negated(phrase, neg_list):
                        continue
                    category_scores[cat] += 12.0
                    if cat == "BATTERY_CHARGING":
                        if phrase == "냉각수 누수":
                            suppress_build_leak = True
                    elif cat == "DRIVING_POWERTRAIN":
                        if any(term in phrase for term in ("브레이크", "페달", "제동", "조향", "오토홀드", "가속", "동력", "구동")):
                            suppress_software_meoktong = True
                        if any(term in phrase for term in ("감속기", "모터", "인버터")):
                            suppress_build_noise = True
                    elif cat == "BUILD_QUALITY":
                        if any(term in phrase for term in ("도어", "캐치", "손잡이", "외캐치", "플러시")):
                            suppress_software_meoktong = True

            # 2. Slang matches with suppression awareness
            for entry in actionable_slang:
                if not entry.defect_category or entry.defect_category not in category_scores:
                    continue
                if exclude_negated and any(_matches_negated_defect_term(dw, entry.term) for dw in neg_list):
                    continue
                if entry.term == "먹통" and suppress_software_meoktong:
                    continue
                if entry.term in ("잡소리", "소음", "찌걱") and suppress_build_noise:
                    continue
                if entry.term == "누수" and suppress_build_leak:
                    continue
                category_scores[entry.defect_category] += entry.severity_weight * 2.5

            # 3. Category keyword map with word boundary and suppression awareness
            for cat, kw_list in CATEGORY_KEYWORD_MAP.items():
                for kw in kw_list:
                    if kw == "먹통" and suppress_software_meoktong:
                        continue
                    if kw in ("소음", "잡소리") and suppress_build_noise:
                        continue
                    if kw == "누수" and cat == "BUILD_QUALITY" and suppress_build_leak:
                        continue
                    if exclude_negated and self._is_phrase_negated(kw, neg_list):
                        continue
                    if matches_category_keyword(cat, kw, text_lower):
                        category_scores[cat] += 1.0

            return category_scores

        category_scores = _score_categories(exclude_negated=bool(neg_list))
        if neg_list and max(category_scores.values()) <= 0.0:
            category_scores = _score_categories(exclude_negated=False)

        # 4. Root Cause Priority Resolution:
        physical_cats = ["BATTERY_CHARGING", "DRIVING_POWERTRAIN", "BUILD_QUALITY", "SOFTWARE_ELECTRONICS"]
        max_physical_score = max(category_scores[c] for c in physical_cats)
        service_score = category_scores["SERVICE_REPAIR_COST"]

        if max_physical_score >= 12.0 and service_score > 0.0:
            category_scores["SERVICE_REPAIR_COST"] = min(service_score, max_physical_score - 1.0)

        # Priority weighting hierarchy in case of close ties:
        # BATTERY_CHARGING / DRIVING_POWERTRAIN (Safety Critical) > SOFTWARE_ELECTRONICS > BUILD_QUALITY > SERVICE_REPAIR_COST
        priority_order = ["BATTERY_CHARGING", "DRIVING_POWERTRAIN", "SOFTWARE_ELECTRONICS", "BUILD_QUALITY", "SERVICE_REPAIR_COST"]
        best_category = max(priority_order, key=lambda c: category_scores[c])
        if category_scores[best_category] > 0.0:
            return best_category

        return "BUILD_QUALITY"

    def calculate_confidence(
        self,
        text: Any,
        category: str,
        slang_matches: Optional[List[SlangEntry]] = None,
        polarity: float = 0.0,
        negated_defects: Optional[List[str]] = None,
        _pre_sanitized: bool = False,
    ) -> float:
        """Calculate statistical confidence score [0.0, 1.0] for defect classification and false-positive suppression."""
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        if not text_str or len(text_str) <= 1:
            return 0.0

        slang_matches = slang_matches if slang_matches is not None else find_matching_slang(text_str)
        negated_defects = negated_defects or []
        text_lower = text_str.lower()
        actionable_slang = self._filter_actionable_slang(slang_matches, text_lower)

        cat_key = category if isinstance(category, str) else ""
        if isinstance(polarity, bool) or not isinstance(polarity, (int, float)) or not math.isfinite(polarity):
            safe_polarity = 0.0
        else:
            safe_polarity = float(polarity)

        confidence = 0.0

        # 1. Technical component keyword from category map
        has_comp_kw = any(
            matches_category_keyword(cat_key, kw, text_lower)
            for kw in CATEGORY_KEYWORD_MAP.get(cat_key, [])
        )
        if has_comp_kw:
            confidence += 0.20

        # 2. Defect slang entry for this category
        cat_slang = [e for e in actionable_slang if e.defect_category == cat_key]
        if cat_slang:
            max_sev = max(e.severity_weight for e in cat_slang)
            confidence += 0.25 * (max_sev / 5.0)

        # 3. Operational symptom predicate (including concrete physical defect nouns)
        has_symptom = _has_symptom_predicate(text_str)
        if not has_symptom:
            concrete_symptoms = (
                "소음", "이음", "떨림", "흔들림", "진동", "파손",
                "오작동", "방전", "에러", "버그", "블랙아웃", "불통", "튕김",
            )
            for cs in concrete_symptoms:
                matched = (_RE_DEFECT_IEUM.search(text_lower) is not None) if cs == "이음" else (cs in text_lower)
                if matched and not any(_matches_negated_defect_term(dw, cs) for dw in negated_defects):
                    has_symptom = True
                    break
        if has_symptom:
            confidence += 0.20

        # 4. Ownership anchor
        has_owner = (
            any(anchor and anchor.lower() in text_lower for anchor in OWNERSHIP_ANCHORS)
            or any(op in text_str for op in ("시동", "주행 중", "운전 중", "충전 중", "회전교차로", "교차로", "갓길"))
        )
        if has_owner:
            confidence += 0.15

        # 5. High-precision compound defect match
        category_compounds = COMPOUND_DEFECT_RULES.get(cat_key, [])
        if any(_matches_compound_phrase(cp, text_lower) for cp in category_compounds):
            confidence += 0.20

        # False-positive suppression penalties
        if negated_defects:
            detected_defect_terms = {
                e.term for e in actionable_slang if e.defect_category is not None
            }
            for bw in _BASE_DEFECT_WORDS:
                if bw == "하자":
                    if _RE_DEFECT_HAJA.search(text_lower) is not None:
                        detected_defect_terms.add(bw)
                elif bw == "고장":
                    if _RE_DEFECT_GOJANG.search(text_lower) is not None:
                        detected_defect_terms.add(bw)
                elif bw == "이음":
                    if _RE_DEFECT_IEUM.search(text_lower) is not None:
                        detected_defect_terms.add(bw)
                elif bw in text_lower:
                    detected_defect_terms.add(bw)
            matched_compounds: Set[str] = set()
            existing_lower = {t.lower() for t in detected_defect_terms}
            for cp in category_compounds:
                if cp not in existing_lower and _matches_compound_phrase(cp, text_lower):
                    detected_defect_terms.add(cp)
                    matched_compounds.add(cp)
            if detected_defect_terms:
                negated_count = sum(
                    1
                    for t in detected_defect_terms
                    if any(
                        _matches_negated_defect_term(dw, t)
                        for dw in negated_defects
                    )
                    or (t in matched_compounds and self._is_phrase_negated(t, negated_defects))
                )
                neg_ratio = min(1.0, negated_count / len(detected_defect_terms))
            else:
                neg_ratio = 1.0
            confidence -= 0.40 * neg_ratio
        if safe_polarity > 0.0:
            confidence -= 0.30 * safe_polarity
        if len(text_str) < 25:
            confidence -= 0.15

        return round(max(0.0, min(1.0, confidence)), 4)

    def compute_dsi(
        self,
        text: Any,
        category: str,
        slang_matches: Optional[List[SlangEntry]] = None,
        _pre_sanitized: bool = False,
        negated_defects: Optional[List[str]] = None,
    ) -> Tuple[float, DSIBreakdown]:
        """Calculate 5-Dimensional Defect Severity Index (DSI 0.0 ~ 10.0)."""
        text_str = text if (_pre_sanitized and isinstance(text, str)) else sanitize_text(text)
        slang_matches = slang_matches if slang_matches is not None else find_matching_slang(text_str)
        neg_list = negated_defects or []
        actionable_slang = self._filter_actionable_slang(slang_matches, text_str.lower())
        if neg_list:
            actionable_slang = [
                e for e in actionable_slang
                if not any(_matches_negated_defect_term(dw, e.term) for dw in neg_list)
            ]

        s_safety = max([e.safety_impact for e in actionable_slang] + [0.0])
        s_functional = max([e.functional_impact for e in actionable_slang] + [0.0])
        s_economic = max([e.economic_impact for e in actionable_slang] + [0.0])
        s_social = max([e.social_impact for e in actionable_slang] + [0.0])
        s_convenience = max([e.convenience_impact for e in actionable_slang] + [0.0])

        apply_cat_floor = (
            not neg_list
            or self._category_has_unnegated_defect(text_str, category, slang_matches, neg_list)
        )
        if apply_cat_floor:
            if category == "BATTERY_CHARGING":
                s_safety = max(s_safety, 7.5)
                s_functional = max(s_functional, 8.0)
                s_convenience = max(s_convenience, 6.0)
            elif category == "DRIVING_POWERTRAIN":
                s_safety = max(s_safety, 8.5)
                s_functional = max(s_functional, 7.5)
                s_convenience = max(s_convenience, 6.0)
            elif category == "BUILD_QUALITY":
                s_convenience = max(s_convenience, 7.5)
                s_functional = max(s_functional, 4.0)
            elif category == "SOFTWARE_ELECTRONICS":
                s_functional = max(s_functional, 7.0)
                s_convenience = max(s_convenience, 6.5)
            elif category == "SERVICE_REPAIR_COST":
                s_economic = max(s_economic, 8.5)
                s_social = max(s_social, 7.0)
                s_convenience = max(s_convenience, 6.5)

        if any(
            w in text_str and not any(_matches_negated_defect_term(dw, w) for dw in neg_list)
            for w in ["황천길", "죽을 뻔", "죽는 줄", "식겁", "급발진", "화재", "스펀지 브레이크"]
        ):
            s_safety = max(s_safety, 9.8)
            s_functional = max(s_functional, 9.2)

        if s_safety >= 9.0 or s_functional >= 9.0:
            s_functional = max(s_functional, 9.0)
            s_economic = max(s_economic, 8.5)
            s_social = max(s_social, 8.0)
            s_convenience = max(s_convenience, 8.0)
        elif s_economic >= 8.5:
            s_functional = max(s_functional, 7.5)
            s_social = max(s_social, 8.0)
            s_convenience = max(s_convenience, 7.5)

        s_safety = max(0.0, min(10.0, s_safety))
        s_functional = max(0.0, min(10.0, s_functional))
        s_economic = max(0.0, min(10.0, s_economic))
        s_social = max(0.0, min(10.0, s_social))
        s_convenience = max(0.0, min(10.0, s_convenience))

        dsi_score = (
            0.35 * s_safety
            + 0.25 * s_functional
            + 0.15 * s_economic
            + 0.15 * s_social
            + 0.10 * s_convenience
        )

        clamped_dsi = round(max(0.0, min(10.0, dsi_score)), 2)
        breakdown = DSIBreakdown(
            safety=round(s_safety, 2),
            functional=round(s_functional, 2),
            economic=round(s_economic, 2),
            social=round(s_social, 2),
            convenience=round(s_convenience, 2),
        )
        return clamped_dsi, breakdown

    # -----------------------------------------------------------------
    # Primary Pipeline Entrypoint
    # -----------------------------------------------------------------
    def process_post(self, post: Union[RawPost, Dict[str, Any], None]) -> ComplaintRecord:
        """Execute full 4-stage filter and return ComplaintRecord."""
        if post is None:
            post = RawPost()
        elif isinstance(post, dict):
            post = RawPost.from_dict(post)
        elif not isinstance(post, RawPost):
            # Arbitrary non-RawPost input (str, bytes, scalar, list, etc.)
            post = RawPost(title="", content=post)

        title_str = sanitize_text(post.title, max_len=10_000)
        content_str = sanitize_text(post.content, max_len=50_000)
        combined_text = f"{title_str}\n{content_str}".strip()

        # Handle comments: protect against string splitting into individual characters
        raw_comments = post.comments
        if isinstance(raw_comments, str):
            c_clean = sanitize_text(raw_comments, max_len=10_000)
            safe_comments = [c_clean] if c_clean else []
        elif isinstance(raw_comments, (list, tuple, set)):
            safe_comments = []
            acc_len = len(combined_text)
            for c in raw_comments:
                cleaned = sanitize_text(c, max_len=10_000)
                if cleaned:
                    safe_comments.append(cleaned)
                    acc_len += len(cleaned) + 1
                    if acc_len >= MAX_TEXT_LENGTH:
                        break
        else:
            safe_comments = []

        comments_text = " ".join(safe_comments)
        full_text = f"{combined_text} {comments_text}".strip()
        if len(full_text) > MAX_TEXT_LENGTH:
            full_text = full_text[:MAX_TEXT_LENGTH]

        # Extract vehicle brand and model (bounded input for ReDoS / latency defense)
        vm_content = content_str[:10_000] if len(content_str) > 10_000 else content_str
        brand, model = extract_vehicle_info(title_str, vm_content)

        # Matched slang entries (scanned once and reused across stages)
        slang_matches = find_matching_slang(full_text)
        slang_terms = [e.term for e in slang_matches]

        def _get_verbatim_quote() -> str:
            if (
                type(self)._extract_verbatim_quote is DefectClassifier._extract_verbatim_quote
                and "_extract_verbatim_quote" not in self.__dict__
            ):
                if len(content_str) >= 15:
                    return content_str
                return f"{title_str} {content_str}".strip()
            return self._extract_verbatim_quote(post)

        # STAGE 1: Noise & Exclusion Filter
        is_discarded, s1_reason = self.evaluate_stage1_noise(
            full_text, post.url, slang_matches=slang_matches, _pre_sanitized=True
        )
        if is_discarded:
            return ComplaintRecord(
                id=post.post_id,
                source=post.platform,
                url=post.url,
                title=post.title,
                author=post.author,
                created_at=post.created_at,
                vehicle_brand=brand,
                vehicle_model=model,
                defect_category="BUILD_QUALITY",
                summary="Filtered by Stage 1 Noise & Exclusion",
                verbatim_quote=_get_verbatim_quote(),
                slang_terms_detected=slang_terms,
                sentiment_polarity=0.0,
                negativity_score=0.5,
                severity_index=0.0,
                is_authentic_defect=False,
                filter_reason=s1_reason,
                confidence_score=0.0,
            )

        # STAGE 2: Ownership Anchor Validation
        is_owner, s2_reason = self.evaluate_stage2_ownership(
            full_text, slang_matches=slang_matches, _pre_sanitized=True
        )
        if not is_owner:
            return ComplaintRecord(
                id=post.post_id,
                source=post.platform,
                url=post.url,
                title=post.title,
                author=post.author,
                created_at=post.created_at,
                vehicle_brand=brand,
                vehicle_model=model,
                defect_category="BUILD_QUALITY",
                summary="Filtered by Stage 2 Ownership Verification",
                verbatim_quote=_get_verbatim_quote(),
                slang_terms_detected=slang_terms,
                sentiment_polarity=0.0,
                negativity_score=0.5,
                severity_index=0.0,
                is_authentic_defect=False,
                filter_reason=s2_reason,
                confidence_score=0.0,
            )

        # STAGE 3: Negation, Concessive Scoping, & Sarcasm Resolution
        stage3_res = self.evaluate_stage3_scoping(
            full_text, slang_matches=slang_matches, _pre_sanitized=True
        )
        polarity = stage3_res["polarity"]
        negativity_score = max(0.0, min(1.0, (1.0 - polarity) / 2.0))
        negated_defects = stage3_res.get("negated_defects", [])
        if stage3_res.get("truncated"):
            stage4_text = stage3_res.get("evaluated_text") or full_text
            stage4_slang = find_matching_slang(stage4_text)
        else:
            stage4_text = full_text
            stage4_slang = slang_matches

        # STAGE 4: Defect Actionability Gate & 5-Pillar Classification
        category = self.classify_defect_category(
            stage4_text, stage4_slang, _pre_sanitized=True, negated_defects=negated_defects
        )
        dsi_score, dsi_breakdown = self.compute_dsi(
            stage4_text, category, stage4_slang, _pre_sanitized=True, negated_defects=negated_defects
        )
        confidence_score = self.calculate_confidence(
            stage4_text,
            category,
            stage4_slang,
            polarity,
            negated_defects,
            _pre_sanitized=True,
        )

        verbatim_quote = _get_verbatim_quote()
        qualifies = (polarity <= -0.30 or dsi_score >= 3.5) and len(verbatim_quote) >= 15 and confidence_score >= 0.35

        if polarity >= 0.30 or (
            polarity >= 0.0
            and negated_defects
            and not self._category_has_unnegated_defect(stage4_text, category, stage4_slang, negated_defects)
        ):
            qualifies = False
            filter_reason = "Praise or negated defects; positive polarity"
        elif confidence_score < 0.35:
            qualifies = False
            filter_reason = f"Low confidence defect signal: confidence={confidence_score:.2f} (< 0.35)"
        elif not qualifies:
            filter_reason = f"Fails gate: polarity={polarity:.2f}, dsi={dsi_score:.2f}, quote_len={len(verbatim_quote)}"
        else:
            filter_reason = "PASSED: Authentic EV defect complaint"

        summary = self._generate_summary(title_str, brand, model, category, slang_terms)

        return ComplaintRecord(
            id=post.post_id,
            source=post.platform,
            url=post.url,
            title=post.title,
            author=post.author,
            created_at=post.created_at,
            vehicle_brand=brand,
            vehicle_model=model,
            defect_category=category,
            summary=summary,
            verbatim_quote=verbatim_quote,
            slang_terms_detected=slang_terms,
            sentiment_polarity=polarity,
            negativity_score=negativity_score,
            severity_index=dsi_score,
            is_authentic_defect=qualifies,
            dsi_breakdown=dsi_breakdown,
            filter_reason=filter_reason,
            confidence_score=confidence_score,
        )

    def classify(self, post_or_text: Any) -> ComplaintRecord:
        """Alias for process_post allowing direct text, bytes, dict, or RawPost with bulletproof type safety."""
        if post_or_text is None:
            return self.process_post(RawPost())
        if isinstance(post_or_text, (str, bytes, bytearray)):
            raw = RawPost(title="", content=post_or_text)
            return self.process_post(raw)
        if isinstance(post_or_text, RawPost):
            return self.process_post(post_or_text)
        if isinstance(post_or_text, dict):
            return self.process_post(RawPost.from_dict(post_or_text))
        # Non-string scalar, list, or arbitrary object
        return self.process_post(RawPost(title="", content=post_or_text))

    def _extract_verbatim_quote(self, post: RawPost) -> str:
        """Extract the most emotional and colloquial verbatim quote from the post."""
        content = sanitize_text(post.content)
        if len(content) >= 15:
            return content
        title = sanitize_text(post.title)
        combined = f"{title} {content}".strip()
        return combined

    def _generate_summary(
        self,
        title: str,
        brand: str,
        model: str,
        category: str,
        slang_terms: List[str],
    ) -> str:
        """Produce an informative technical summary of the complaint."""
        cat_desc = {
            "BATTERY_CHARGING": "배터리 충전 및 전원 시스템 결함",
            "DRIVING_POWERTRAIN": "주행 동력계 및 제동/조향 안전 결함",
            "BUILD_QUALITY": "외장 조립 단차, 누수 및 실내 마감 불량",
            "SOFTWARE_ELECTRONICS": "인포테인먼트/OTA 소프트웨어 및 전장 먹통",
            "SERVICE_REPAIR_COST": "AS 서비스센터 입고 지연 및 과다 수리비/감가",
        }.get(category, "차량 결함")

        slang_str = f" ({', '.join(slang_terms[:3])})" if slang_terms else ""
        return f"[{brand} {model}] {cat_desc}: {title}{slang_str}"


# Backward compatibility alias
ContextualDefectFilter = DefectClassifier

__all__ = [
    "DefectClassifier",
    "ContextualDefectFilter",
    "COMPOUND_DEFECT_RULES",
    "NEGATIVE_LEXICON",
    "POSITIVE_LEXICON",
    "normalize_date",
    "sanitize_text",
    "RE_INVALID_CHARS",
    "RE_CLAUSE_SPLIT",
    "RE_TOKENS",
    "RE_HANGUL",
    "RE_AS_KEYWORD",
]
