"""
sentiment_engine.py - Pure Python 3.14 4-Tier Sentiment Polarity & Defect Severity Index (DSI) Scorer.

Implements:
1. 4-Tier Sentiment Polarity Classifier:
   - POSITIVE: +0.30 ~ +1.00
   - NEUTRAL: -0.29 ~ +0.29
   - NEGATIVE: -0.30 ~ -0.69
   - STRONGLY_NEGATIVE / DEROGATORY: -0.70 ~ -1.00
2. Context Window Modifiers:
   - Intensifiers (Super: x1.8, Standard: x1.4, Diminishers: x0.6)
   - Negators (안, 못, 전혀, 결코 -> inverts sign x -0.85)
   - Concessives (하지만, 그러나 -> previous x0.5, next x1.5)
3. 5-Dimensional Defect Severity Index (DSI: 0.0 - 10.0):
   DSI = 0.35 * S_safety + 0.25 * S_functional + 0.15 * S_economic + 0.15 * S_social + 0.10 * S_convenience

Zero external runtime dependencies. Standard library only.
"""

from dataclasses import dataclass, field
import json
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
except ImportError:
    from domain_tokenizer import BASE_AUTOMOTIVE_LEXICON, DomainTokenizer


@dataclass
class SentimentResult:
    """Structured result from sentiment and DSI analysis."""
    polarity_score: float
    tier_label: str
    dsi_score: float
    dsi_breakdown: Dict[str, float]
    detected_complaints: List[str]
    intensity_multiplier: float
    negation_flag: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "polarity_score": self.polarity_score,
            "tier_label": self.tier_label,
            "dsi_score": self.dsi_score,
            "dsi_breakdown": self.dsi_breakdown,
            "detected_complaints": self.detected_complaints,
            "intensity_multiplier": self.intensity_multiplier,
            "negation_flag": self.negation_flag,
        }


class SentimentEngine:
    """
    Automotive Domain Sentiment & Defect Severity Evaluation Engine.
    Combines rule-based contextual polarity propagation with multi-attribute DSI scoring.
    """

    # Intensifier Lexicon with context multiplier weights
    INTENSIFIERS: Dict[str, float] = {
        # Super intensifiers (Extreme community emotion & rage)
        "존나": 1.9, "개": 1.8, "씹": 1.9, "극악": 2.0, "역대급": 1.8, "핵": 1.8,
        "절대": 1.6, "완전": 1.5,
        # Standard intensifiers
        "진짜": 1.4, "너무": 1.4, "매우": 1.4, "엄청": 1.4, "상당히": 1.3,
        "대단히": 1.3, "심각": 1.5, "극심": 1.6, "제대로": 1.3, "오지게": 1.5,
        # Diminishers
        "약간": 0.6, "조금": 0.6, "살짝": 0.7, "다소": 0.7, "그나마": 0.6, "그럭저럭": 0.6,
    }

    # Negation Operators
    NEGATORS: Set[str] = {
        "안", "못", "없", "아니", "결코", "전혀", "1도", "하나도", "아님", "없음", "불가", "금지", "제외"
    }

    # Concessive Transition Markers
    CONCESSIVES: Set[str] = {
        "하지만", "그러나", "그렇지만", "반면에", "다만", "그럼에도", "근데", "하지만서도"
    }

    # Domain Polarity Lexicon (-1.0 to +1.0)
    POLARITY_LEXICON: Dict[str, float] = {
        # Strongly Negative / Derogatory (-0.75 ~ -1.0)
        "최악": -0.95, "쓰레기": -0.90, "노답": -0.85, "개판": -0.85,
        "폭망": -0.90, "개빡": -0.90, "시발": -0.90, "미쳤": -0.85,
        "시한폭탄": -1.0, "움직이는 시한폭탄": -1.0, "화재 테러범": -1.0, "화재테러": -1.0,
        "불쇼": -1.0, "자폭차": -1.0, "황천길": -1.0, "황천길 익스프레스": -1.0,
        "벽돌": -0.95, "벽돌차": -0.95, "벽돌방전": -0.95, "급발진": -1.0,
        "피쉬테일": -0.90, "차체 털림": -0.85, "팬텀 브레이킹": -0.90, "유령 급제동": -0.90,
        "롤백": -0.85, "롤백 덜컹": -0.85, "등판불능": -0.90, "등판불가": -0.90,
        "짱깨차": -0.90, "짱차": -0.85, "짱개차": -0.90, "바퀴달린 알리익스프레스": -0.85,
        "바퀴달린 알리": -0.85, "알리트럭": -0.80, "짱트럭": -0.80, "보조금 털이범": -0.80,
        "지하주차장 입차거부": -0.90, "입차거부": -0.90, "입차금지": -0.90, "중량초과": -0.80,
        "감가폭탄": -0.85, "감가상각 지옥": -0.85, "뻥배터리": -0.90,
        # Multi-Brand Critical Additions
        "ICCU 폭탄": -1.0, "ICCU폭탄": -1.0, "ICCU 터짐": -1.0, "ICCU터짐": -1.0,
        "폭탄 돌리기": -0.90, "파라시스 폭탄": -1.0, "파라시스폭탄": -1.0, "파라시스": -0.75,
        "옥토밸브 사망": -1.0, "옥토밸브사망": -1.0, "얼음방 에디션": -0.95, "얼음방에디션": -0.95,
        "냉동고 타이칸": -0.95, "냉동고타이칸": -0.95, "전손 폭탄": -1.0, "전손폭탄": -1.0,
        "7천만원 전손": -1.0, "7천만원전손": -1.0, "하부 긁힘 2천만 원": -0.95, "배터리 전손": -0.95,
        "스펀지 브레이크": -0.90, "스펀지브레이크": -0.90, "허당 브레이크": -0.90, "허당브레이크": -0.90,
        "벽돌 페달": -0.95, "벽돌페달": -0.95, "볼트 화재": -1.0, "볼트화재": -1.0,
        "정신병 와이퍼": -0.90, "정신병와이퍼": -0.90, "자석 핸들": -0.85, "자석핸들": -0.85,
        "램프 꽂힘": -0.90, "램프꽂힘": -0.90, "티캠 먹통": -0.85, "티캠먹통": -0.85,
        "할증 폭탄": -0.90, "할증폭탄": -0.90,

        # Negative (-0.35 ~ -0.70)
        "굼벵이 충전": -0.70, "반토막 충전": -0.65, "통신 튕김": -0.70, "환경부 튕김": -0.70,
        "세션 튕김": -0.70, "통신 에러": -0.65, "통신 락": -0.65, "충전건 고착": -0.70,
        "물림 현상": -0.65, "12V 저전압 방전": -0.75, "12V방전": -0.75, "단차 누수": -0.70,
        "단차": -0.55, "누수": -0.70, "웨더스트립": -0.55, "워터파크": -0.70,
        "배트맨 타이어": -0.80, "빙판 썰매": -0.75, "스케이트 타이어": -0.75,
        "수막현상": -0.75, "휠스핀": -0.70, "슬립": -0.65, "거북이 모드": -0.75,
        "거북이등": -0.75, "열 쓰로틀링": -0.75, "쓰로틀링": -0.70, "출력 저하": -0.70,
        "3D 어라운드뷰 왜곡": -0.65, "어라운드뷰 왜곡": -0.65, "어안렌즈 굴절": -0.65,
        "프레임 드랍": -0.60, "어지럼증 뷰": -0.60, "고스트 비핑": -0.55,
        "와이퍼 채터링": -0.50, "채터링 소음": -0.50, "디프로스트": -0.60,
        "하부 부식": -0.65, "서브프레임 부식": -0.65, "부품 수급 3개월": -0.75,
        "부품 수급": -0.70, "이중주차 불가": -0.65, "N단 중립주차 불가": -0.65,
        "연석 충돌": -0.75, "갈지자 자율주행": -0.70, "뻥스펙": -0.65,
        "불안": -0.60, "공포": -0.80, "답답": -0.55, "짜증": -0.60, "위험": -0.80,
        "후회": -0.70, "비추": -0.75, "사지마": -0.85, "결함": -0.65, "고장": -0.65,
        # Multi-Brand Negative Additions
        "마른 와이퍼질": -0.70, "마른와이퍼질": -0.70, "휠빵": -0.65, "진흙 반죽": -0.65,
        "진흙반죽": -0.65, "뱀파이어 드레인": -0.70, "뱀파이어드레인": -0.70, "눈꽃 마크": -0.70,
        "눈꽃마크": -0.70, "귀신 소리": -0.65, "귀신소리": -0.65, "슈차 지옥": -0.65,
        "슈차지옥": -0.65, "DC콤보 벽돌": -0.60, "테슬람": -0.70, "뒤유리 걸레짝": -0.75,
        "뒤유리걸레짝": -0.75, "블라인드 에디션": -0.75, "블라인드에디션": -0.75,
        "완속 반토막 패치": -0.75, "완속반토막": -0.70, "꼼수 리콜": -0.75, "블핸 퇴짜": -0.70,
        "블핸퇴짜": -0.70, "하이테크 유배": -0.75, "하이테크유배": -0.75, "원격주차 휠스킨": -0.70,
        "원격주차휠스킨": -0.70, "연석 그라인더": -0.70, "히터 찬바람": -0.75, "히터찬바람": -0.75,
        "전원공급시스템": -0.75, "하이퍼스크린 블랙아웃": -0.80, "CCU 사망": -0.80, "CCU사망": -0.80,
        "골병 승차감": -0.65, "골병승차감": -0.65, "80프로 락": -0.70, "80프로락": -0.70,
        "얼티엄 벽돌": -0.80, "얼티엄벽돌": -0.80, "MCU 블랙아웃": -0.80, "단차 감성": -0.60,

        # Neutral (-0.20 ~ +0.20)
        "스펙": 0.0, "카탈로그": 0.0, "출시": 0.05, "보조금": 0.0, "가격": 0.0,
        "LFP": -0.05, "삼원계": 0.05, "주행거리": 0.0, "공차중량": -0.05, "전폭": -0.05,
        "충전소": 0.0, "고속도로": 0.0, "지하주차장": -0.10, "테스트": 0.0,
        "E-GMP": 0.0, "V2L": 0.10, "800V": 0.10, "오토파일럿": 0.0,

        # Positive (+0.35 ~ +0.90)
        "가성비": 0.60, "만족": 0.75, "우수": 0.75, "최고": 0.85, "훌륭": 0.80,
        "편리": 0.65, "쾌적": 0.70, "넉넉": 0.55, "조용": 0.60, "정숙": 0.65,
        "저렴": 0.50, "추천": 0.70, "합리적": 0.60, "넓음": 0.55, "도움": 0.50
    }

    # Pre-allocated DSI matching rules: (keywords_tuple, weight, description)
    _DSI_SAFETY_RULES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
        (("화재", "불쇼", "시한폭탄", "자폭차", "황천길", "급발진", "파라시스폭탄", "볼트화재"), 9.8, "화재 포비아 및 열폭주 안전 불신"),
        (("옥토밸브", "얼음방", "냉동고타이칸", "히터찬바람"), 9.6, "혹한기 열관리/히터 고장 및 앞유리 성에 시야 상실"),
        (("ICCU", "전원공급시스템", "통합충전제어장치"), 9.6, "ICCU 파워모듈 소손 및 고속 주행 셧다운"),
        (("벽돌페달", "스펀지브레이크", "허당브레이크", "브레이크"), 9.4, "전자식 통합 브레이크 부스트 상실 및 제동 밀림"),
        (("피쉬테일", "수막현상", "배트맨타이어", "스케이트", "빙판"), 9.2, "빗길 타이어 수막현상 및 회생제동 피쉬테일"),
        (("정신병와이퍼", "마른와이퍼질", "블라인드에디션", "뒤유리걸레짝"), 9.0, "우천 시 시야 차단 (오토와이퍼 오류 / 리어와이퍼 부재)"),
        (("팬텀", "유령", "고스트브레이킹", "램프꽂힘", "갈지자"), 8.8, "ADAS / 주차 램프 센서 오인식 유령 급제동"),
        (("롤백", "뒤로밀림", "밀림", "오토홀드"), 8.5, "경사로 정차 후 출발 시 롤백 덜컹"),
        (("벽돌", "방전", "0%"), 8.5, "주행 중 BMS SOC 급락 및 벽돌 셧다운"),
    )
    _DSI_FUNCTIONAL_RULES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
        (("완속반토막", "3.5kW", "꼼수리콜"), 8.8, "완속 충전 과열 3.5kW 강제 다운그레이드 패치"),
        (("튕김", "PLC", "통신에러", "통신락", "환경부", "세션", "CCU"), 8.5, "공용 급속 충전기 PLC 통신 오류 및 세션 튕김"),
        (("TCAM", "티캠", "페이스커넥트"), 8.5, "통신 모듈 먹통 및 스마트키 / 키리스 엔트리 불가"),
        (("12V", "보조배터리", "방전", "먹통", "MCU블랙아웃", "하이퍼스크린"), 8.4, "12V 저전압 배터리 방전 / 디스플레이 블랙아웃"),
        (("거북이", "쓰로틀링", "과열", "출력제한", "등판불능", "프리컨"), 8.0, "산길 등판 모터 발열 쓰로틀링 (거북이모드)"),
        (("고착", "물림", "안빠짐", "락결빙", "충전구결빙"), 7.8, "충전 커넥터 락 고착 및 충전구 결빙 분리 불가"),
    )
    _DSI_ECONOMIC_RULES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
        (("기가캐스팅", "전손", "7천만원", "2천만원", "배터리교체", "하부긁힘"), 9.8, "경미한 하부 충돌/단차에도 수천만원 배터리·차체 통교체 전손"),
        (("할증", "보험료", "자차거부"), 9.2, "높은 손해율로 인한 자차 보험료 폭등 및 인수 거절"),
        (("감가폭탄", "감가상각", "중고차", "반값", "똥값"), 9.0, "중고차 시장 기피 및 극심한 감가폭탄"),
        (("부품수급", "3개월", "블루핸즈거부", "블핸퇴짜", "하이테크유배", "서비스센터"), 8.5, "직영 AS 정비 인력 부족 및 수개월 수리 대기 유배"),
    )
    _DSI_SOCIAL_RULES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
        (("입차거부", "입차금지", "지하주차장", "입대의", "주민", "포스트잇"), 9.5, "아파트 지하주차장 입차 거부 및 주민 갈등"),
        (("이중주차", "N단", "중립"), 8.8, "N단 중립 이중주차 불가로 인한 주차장 멱살잡이"),
        (("짱깨차", "짱차", "테슬람", "알리익스프레스", "조롱", "왕따"), 8.5, "특정 전기차 브랜드를 향한 사회적 비하 및 멸칭"),
    )
    _DSI_CONVENIENCE_RULES: Tuple[Tuple[Tuple[str, ...], float, str], ...] = (
        (("뱀파이어드레인", "센트리", "감시모드"), 8.8, "센트리 모드 배터리 상시 방전 (뱀파이어 드레인)"),
        (("휠빵", "위버터빈", "원격주차", "RSPA", "연석"), 8.5, "돌출 림 및 주차 센서 오판으로 인한 휠 연석 긁힘"),
        (("귀신소리", "어퍼암", "자석핸들", "골병승차감"), 8.5, "하체 삐걱 소음 / 스티어링 걸림 / 딱딱한 승차감"),
        (("어라운드뷰", "왜곡", "진흙반죽", "어안", "프레임드랍"), 8.0, "3D 어라운드뷰 왜곡 및 비전 주차 거리 오차"),
        (("굼벵이", "저온충전", "슈차지옥"), 8.0, "충전소 대기 체증 및 저온 충전 속도 저하"),
        (("단차", "누수", "웨더스트립", "워터파크"), 7.8, "차체 단차로 인한 풍절음 및 빗물 누수"),
    )

    _POST_NEGATORS: Set[str] = {"없음", "아님", "불가"}
    _CLAUSE_DELIM_CHARS: Tuple[str, ...] = (".", ",", "!", "?", ";", ":")
    _ZERO_PCT_RE = re.compile(r"(?<!\d)0%")
    _CCU_RE = re.compile(r"(?<![A-Za-z])CCU(?![A-Za-z])")

    def __init__(self, tokenizer: Optional[DomainTokenizer] = None):
        self.tokenizer = tokenizer or DomainTokenizer()
        self._polarity_compact: Dict[str, float] = {}
        self._build_polarity_index()

    def _build_polarity_index(self) -> None:
        """Build spaceless and canonical-name polarity lookup indices."""
        for k, v in self.POLARITY_LEXICON.items():
            self._polarity_compact[k.replace(" ", "")] = v
        for term, _cat, _weight, canon in BASE_AUTOMOTIVE_LEXICON:
            pol = self.POLARITY_LEXICON.get(term)
            if pol is None:
                pol = self._polarity_compact.get(term.replace(" ", ""))
            if pol is not None and canon:
                self._polarity_compact.setdefault(canon, pol)
                self._polarity_compact.setdefault(canon.replace(" ", ""), pol)

    def _lookup_polarity(self, stem: str, raw: str) -> Optional[float]:
        """Look up polarity across exact, punctuation-trimmed, spaceless, and canonical keys."""
        for candidate in (stem, raw):
            if not candidate:
                continue
            pol = self.POLARITY_LEXICON.get(candidate)
            if pol is not None:
                return pol
            trimmed = candidate.rstrip(".,!?;:")
            if trimmed:
                pol = self.POLARITY_LEXICON.get(trimmed)
                if pol is not None:
                    return pol
                compact = trimmed.replace(" ", "")
                pol = self._polarity_compact.get(compact)
                if pol is not None:
                    return pol
                pol = self._polarity_compact.get(trimmed)
                if pol is not None:
                    return pol
        return None

    @classmethod
    def _apply_dsi_rules(
        cls,
        raw: str,
        stem: str,
        current_score: float,
        rules: Tuple[Tuple[Tuple[str, ...], float, str], ...],
        detected_complaints: List[str],
    ) -> float:
        """Apply first matching DSI rule for a dimension and record complaint label."""
        raw_compact = raw.replace(" ", "")
        stem_compact = stem.replace(" ", "")
        for keywords, weight, label in rules:
            matched = False
            for kw in keywords:
                if kw == "0%":
                    if (
                        cls._ZERO_PCT_RE.search(stem)
                        or cls._ZERO_PCT_RE.search(raw)
                        or cls._ZERO_PCT_RE.search(stem_compact)
                        or cls._ZERO_PCT_RE.search(raw_compact)
                    ):
                        matched = True
                        break
                elif kw == "CCU":
                    if (
                        cls._CCU_RE.search(stem)
                        or cls._CCU_RE.search(raw)
                        or cls._CCU_RE.search(stem_compact)
                        or cls._CCU_RE.search(raw_compact)
                    ):
                        matched = True
                        break
                elif kw in stem or kw in raw or kw in stem_compact or kw in raw_compact:
                    matched = True
                    break
            if matched:
                detected_complaints.append(label)
                return max(current_score, weight)
        return current_score

    def _lookup_predicate_polarity(self, stem: str, raw: str) -> Optional[float]:
        """Look up polarity for a negated_predicate, falling back to longest lexicon prefix."""
        pol = self._lookup_polarity(stem, raw)
        if pol is not None:
            return pol
        best_score: Tuple[int, int] = (0, 0)
        best_pol: Optional[float] = None
        for candidate in (stem, raw):
            if not candidate:
                continue
            cand_variants = [candidate]
            cand_compact = candidate.replace(" ", "")
            if cand_compact and cand_compact != candidate:
                cand_variants.append(cand_compact)
            for cand in cand_variants:
                for lex in (self.POLARITY_LEXICON, self._polarity_compact):
                    for key, val in lex.items():
                        if len(key) >= 2 and cand.startswith(key):
                            key_score = (len(key.replace(" ", "")), len(key))
                            if key_score > best_score:
                                best_score = key_score
                                best_pol = val
        return best_pol

    def _update_intensifier(self, raw: str, stem: str, current_multiplier: float) -> Optional[float]:
        """Return updated multiplier if token is an intensifier/diminisher, else None."""
        if raw in self.INTENSIFIERS or stem in self.INTENSIFIERS:
            factor = self.INTENSIFIERS.get(raw, self.INTENSIFIERS.get(stem, 1.0))
            if factor < 1.0:
                return factor if current_multiplier == 1.0 else current_multiplier * factor
            return max(current_multiplier, factor) if current_multiplier >= 1.0 else current_multiplier * factor
        return None

    def classify(
        self,
        raw_text: str,
        tokens: Optional[List[Dict[str, Any]]] = None
    ) -> SentimentResult:
        """
        Evaluate 4-tier sentiment polarity and 5-dimension DSI score for given text.
        """
        if tokens is None:
            tokens = self.tokenizer.tokenize(raw_text)
        if not isinstance(tokens, (list, tuple)):
            tokens = []

        total_score = 0.0
        score_count = 0
        current_multiplier = 1.0
        applied_multiplier: Optional[float] = None
        negate_flag = False
        negation_detected = False
        concessive_multiplier = 1.0
        last_scored_delta: Optional[float] = None
        last_scored_was_negated = False

        detected_complaints: List[str] = []

        # DSI Dimension Max Accumulators (0.0 to 10.0)
        s_safety = 0.0
        s_functional = 0.0
        s_economic = 0.0
        s_social = 0.0
        s_convenience = 0.0

        for i, tok in enumerate(tokens):
            if not isinstance(tok, dict):
                continue
            raw = str(tok.get("raw") or "")
            stem = str(tok.get("stem") or "")
            cat = str(tok.get("category") or "")

            raw_stripped = raw.strip()
            ends_clause = raw_stripped.endswith(self._CLAUSE_DELIM_CHARS)
            raw_clean = raw_stripped.rstrip(".,!?;:")
            stem_clean = stem.strip().rstrip(".,!?;:")

            if raw_stripped in self._CLAUSE_DELIM_CHARS:
                negate_flag = False
                current_multiplier = 1.0
                last_scored_delta = None
                last_scored_was_negated = False
                continue

            # 1. Concessive Transition Check
            if raw_clean in self.CONCESSIVES or stem_clean in self.CONCESSIVES:
                # Downweight preceding clauses, boost subsequent clauses
                total_score *= 0.5
                concessive_multiplier = 1.5
                negate_flag = False
                current_multiplier = 1.0
                last_scored_delta = None
                last_scored_was_negated = False
                continue

            # Expand unified negated_predicate tokens emitted by DomainTokenizer._unify_negations
            pred_is_modifier = False
            if cat == "negated_predicate" and "_" in stem:
                mod_stem, pred_stem = stem.split("_", 1)
                raw_parts = raw.split(None, 1)
                mod_raw = raw_parts[0] if raw_parts else mod_stem
                pred_raw = raw_parts[1] if len(raw_parts) > 1 else pred_stem

                mod_raw_clean = mod_raw.strip().rstrip(".,!?;:")
                mod_stem_clean = mod_stem.strip().rstrip(".,!?;:")
                pred_raw_clean = pred_raw.strip().rstrip(".,!?;:")
                pred_stem_clean = pred_stem.strip().rstrip(".,!?;:")

                updated_mult = self._update_intensifier(mod_raw_clean, mod_stem_clean, current_multiplier)
                if updated_mult is not None:
                    current_multiplier = updated_mult
                if mod_raw_clean in self.NEGATORS or mod_stem_clean in self.NEGATORS:
                    negate_flag = True
                    negation_detected = True

                base_pol = self._lookup_predicate_polarity(pred_stem_clean, pred_raw_clean)
                if base_pol is None:
                    if pred_raw_clean in self._POST_NEGATORS or pred_stem_clean in self._POST_NEGATORS:
                        negation_detected = True
                        if last_scored_delta is not None and not last_scored_was_negated:
                            inverted = max(-1.0, min(1.0, last_scored_delta * -0.85))
                            total_score = total_score - last_scored_delta + inverted
                            last_scored_delta = inverted
                            last_scored_was_negated = True
                        negate_flag = False
                        current_multiplier = 1.0
                    else:
                        pred_updated_mult = self._update_intensifier(
                            pred_raw_clean, pred_stem_clean, current_multiplier
                        )
                        if pred_updated_mult is not None:
                            current_multiplier = pred_updated_mult
                            pred_is_modifier = True
                        if pred_raw_clean in self.NEGATORS or pred_stem_clean in self.NEGATORS:
                            negate_flag = True
                            negation_detected = True
                            pred_is_modifier = True
            elif raw_clean in self._POST_NEGATORS or stem_clean in self._POST_NEGATORS:
                # Post-positioned Korean negator ('없음', '아님', '불가') applies backward to preceding scored clause
                negation_detected = True
                if last_scored_delta is not None and not last_scored_was_negated:
                    inverted = max(-1.0, min(1.0, last_scored_delta * -0.85))
                    total_score = total_score - last_scored_delta + inverted
                    last_scored_delta = inverted
                    last_scored_was_negated = True
                negate_flag = False
                current_multiplier = 1.0
                base_pol = None
            else:
                # 2. Intensifier / Diminisher Check
                updated_mult = self._update_intensifier(raw_clean, stem_clean, current_multiplier)
                if updated_mult is not None:
                    current_multiplier = updated_mult
                    if ends_clause:
                        negate_flag = False
                        current_multiplier = 1.0
                        last_scored_delta = None
                        last_scored_was_negated = False
                    continue

                # 3. Negator Check
                if raw_clean in self.NEGATORS or stem_clean in self.NEGATORS:
                    negate_flag = True
                    negation_detected = True
                    if ends_clause:
                        negate_flag = False
                        current_multiplier = 1.0
                        last_scored_delta = None
                        last_scored_was_negated = False
                    continue

                # 4. Sentiment Polarity Lookup
                base_pol = self._lookup_polarity(stem, raw)

            if base_pol is not None:
                effective_score = base_pol * current_multiplier * concessive_multiplier
                was_negated_here = negate_flag
                if negate_flag:
                    effective_score *= -0.85
                    negate_flag = False

                # Clamp score
                effective_score = max(-1.0, min(1.0, effective_score))
                total_score += effective_score
                score_count += 1
                last_scored_delta = effective_score
                last_scored_was_negated = was_negated_here
                if current_multiplier != 1.0:
                    if applied_multiplier is None or abs(current_multiplier - 1.0) >= abs(applied_multiplier - 1.0):
                        applied_multiplier = current_multiplier
                if raw_clean == "황천길" or stem_clean == "황천길":
                    if applied_multiplier is None or abs(2.0 - 1.0) >= abs(applied_multiplier - 1.0):
                        applied_multiplier = 2.0
                current_multiplier = 1.0
            elif cat == "negated_predicate" and not pred_is_modifier:
                negate_flag = False
                current_multiplier = 1.0
                last_scored_delta = None
                last_scored_was_negated = False

            # 5. DSI Multi-Dimensional Attribute Scoring
            s_safety = self._apply_dsi_rules(raw, stem, s_safety, self._DSI_SAFETY_RULES, detected_complaints)
            s_functional = self._apply_dsi_rules(raw, stem, s_functional, self._DSI_FUNCTIONAL_RULES, detected_complaints)
            s_economic = self._apply_dsi_rules(raw, stem, s_economic, self._DSI_ECONOMIC_RULES, detected_complaints)
            s_social = self._apply_dsi_rules(raw, stem, s_social, self._DSI_SOCIAL_RULES, detected_complaints)
            s_convenience = self._apply_dsi_rules(raw, stem, s_convenience, self._DSI_CONVENIENCE_RULES, detected_complaints)

            if ends_clause:
                negate_flag = False
                current_multiplier = 1.0
                last_scored_delta = None
                last_scored_was_negated = False

        # Compute Final Polarity
        if score_count > 0:
            final_polarity = total_score / score_count
        else:
            # Fallback based on DSI presence or default complaint tendency
            has_severe = (s_safety > 0 or s_functional > 0 or s_social > 0)
            final_polarity = -0.55 if has_severe else -0.15

        final_polarity = max(-1.0, min(1.0, round(final_polarity, 3)))
        if final_polarity == 0.0:
            final_polarity = 0.0

        # Assign 4-Tier Label
        if final_polarity >= 0.30:
            tier_label = "POSITIVE"
        elif final_polarity >= -0.29:
            tier_label = "NEUTRAL"
        elif final_polarity >= -0.69:
            tier_label = "NEGATIVE"
        else:
            tier_label = "STRONGLY_NEGATIVE"

        # Compute Defect Severity Index (0.0 to 10.0)
        s_safety = max(0.0, min(10.0, s_safety))
        s_functional = max(0.0, min(10.0, s_functional))
        s_economic = max(0.0, min(10.0, s_economic))
        s_social = max(0.0, min(10.0, s_social))
        s_convenience = max(0.0, min(10.0, s_convenience))
        dsi_score = (
            0.35 * s_safety +
            0.25 * s_functional +
            0.15 * s_economic +
            0.15 * s_social +
            0.10 * s_convenience
        )
        dsi_score = round(max(0.0, min(10.0, dsi_score)), 2) + 0.0

        breakdown = {
            "safety": round(s_safety, 2) + 0.0,
            "functional": round(s_functional, 2) + 0.0,
            "economic": round(s_economic, 2) + 0.0,
            "social": round(s_social, 2) + 0.0,
            "convenience": round(s_convenience, 2) + 0.0,
        }

        # Deduplicate detected complaints
        unique_complaints = sorted(list(set(detected_complaints)))

        return SentimentResult(
            polarity_score=final_polarity,
            tier_label=tier_label,
            dsi_score=dsi_score,
            dsi_breakdown=breakdown,
            detected_complaints=unique_complaints,
            intensity_multiplier=applied_multiplier if applied_multiplier is not None else current_multiplier,
            negation_flag=negation_detected
        )


def main():
    """CLI test harness for sentiment engine."""
    engine = SentimentEngine()
    test_cases = [
        "가성비 하나는 진짜 최고고 실내 공간도 완전 만족스럽네요 추천합니다",
        "단순히 출시 일정과 보조금 규격을 확인하고 있습니다",
        "조립 단차가 약간 아쉽고 와이퍼 소음이 살짝 신경 쓰이네요",
        "배트맨타이어 빗길 수막현상으로 피쉬테일 털리고 지하주차장 입차거부까지 당함 짱깨차 존나 노답이다",
        "고속도로 달리다가 BMS 20%에서 0%로 급락하며 차 셧다운되고 벽돌됨 진짜 죽을뻔함"
    ]

    print("=" * 70)
    print("4-TIER SENTIMENT & DSI SCORING TEST RUN")
    print("=" * 70)
    for text in test_cases:
        res = engine.classify(text)
        print(f"Text: {text}")
        print(f"  -> Polarity: {res.polarity_score:+.3f} | Tier: {res.tier_label:<18} | DSI: {res.dsi_score:.2f} / 10.0")
        print(f"  -> Breakdown: Safety={res.dsi_breakdown['safety']}, Func={res.dsi_breakdown['functional']}, Social={res.dsi_breakdown['social']}")
        print(f"  -> Complaints: {res.detected_complaints}")
        print("-" * 70)


if __name__ == "__main__":
    main()
