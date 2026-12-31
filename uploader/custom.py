"""요청형 게시물.

- topic: 주제를 주면 claude -p가 웹 검색으로 조사해 카드뉴스 원고를 쓰고, 카드로 만든다.
  design="template" 이면 우리 템플릿, design="free" 면 공개 디자인 스킬
  (prompts/anthropic-skills: frontend-design, canvas-design · Apache-2.0)을 지침으로 Claude가 HTML을 직접 디자인한다.
- post: 이미 만든 이미지·영상과 캡션으로 바로 초안을 만든다 (대화로 요청받아 Claude Code가 준비한 자료 등).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

from .browser import launch, tempdir
from .caption import ACCOUNT_RULES, BRAND, EN_RULE, CaptionError, call_claude, check_script, parse_json, style_problems
from .cards.render import FONTS, SIZE, render

log = logging.getLogger("uploader")
ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "prompts" / "anthropic-skills"

CONTENT_PROMPT = """너는 한국어 인스타그램 카드뉴스 에디터다. 아래 주제로 카드뉴스 원고를 만든다.

# 주제
{topic}

{account_rules}

# 할 일
1. 웹 검색으로 최신·정확한 사실을 모은다. 출처가 확인된 내용만 쓴다. 불확실하면 빼거나 "확인되지 않음"이라고 쓴다.
2. 슬라이드 {n_min}~{n_max}장. 한 편 전체가 질문 하나에 답하는 짧은 이야기가 되게 한다
   (궁금증 → 답 → 왜 그런지 → 그래서 로봇에겐? → 한 장 요약). 장마다 메시지는 딱 하나, 3초 안에 읽히게.
   장 종류(type)를 섞어 쓴다. 같은 type을 두 장 연달아 쓰지 않고(웹툰 컷 scene 만 세 장까지 연달아), points 는 한 편에 많아야 1장.
   - cover: 표지. 결론이나 반전이 느껴지는 궁금한 한 줄(22자 이내) + 부제 한 줄. points 는 빈 배열.
     좋은 예: "차에서 찍은 전봇대가 기울었다?" / 나쁜 예: "충격적인 사실", "로봇 기초 정리" (내용 없는 낚시·과장 금지).
   - quiz: 독자가 맞혀 보는 질문 + 보기 2~3개(각 15자 이내). 바로 다음 장은 반드시 answer
     (이야기로 쓰는 편은 정답을 대사로 터뜨리는 scene 도 된다. 그 scene 의 fact 에 정답을 적는다).
   - answer: 정답(value, 15자 이내) + 이유 한두 문장(body, 60자 이내).
   - statement: 이 편의 핵심 문장 하나를 크게(title, 25자 이내) + 덧붙임(body, 60자 이내) + 위의 작은 말(eyebrow, 10자 이내).
   - vs: 두 가지 비교. left·right 각각 head(10자 이내) + body(두 줄, 줄마다 15자 이내, 줄 사이 \\n) + 아래 한 줄 결론(body, 없으면 null).
   - steps: 과정 3~4단계. head 15자 이내, body 20자 이내.
   - stat: 공식 자료에 있는 숫자가 이야기의 핵심일 때만.
   - points: 항목 2~3개 정리가 꼭 필요할 때만 (head + 40자 이내 body).
   - summary: 마지막 장. items 3개(각 30자 이내) + try(독자가 휴대폰 등으로 직접 해 볼 수 있는 것, 없으면 null)
     + next(다음 편 예고 내용만. 카드에 '다음 편' 머리말이 붙으니 '다음 편'·'예고'로 시작하지 않는다. 없으면 null)
     + source(1차 출처). try 칸에도 '직접 해 보기'·'더 읽을거리' 머리말이 붙으니 쓰지 않는다.
   - scene: 웹툰 한 컷 (이야기로 쓰는 편에서만). narration(내레이션, 30자 이내, 없으면 null) + lines(말풍선 1~2개:
     who 누가(6자 이내), text 25자 이내, tone "normal"|"shout") + sfx(효과음 6자 이내, 예 "쾅!", "두둥", "…", 없으면 null)
     + fact(진짜 과학 한 줄, 45자 이내: 이 컷 대사 속 원리·정답·숫자를 정확한 말로. 원리를 말하는 컷에만, 아니면 null.
       '정답'·'진짜 과학' 머리말은 카드에 따로 붙으니 쓰지 않는다)
     + draw(그림 연출: 장소·등장인물·표정·구도·효과를 한두 문장으로. 원리 컷이면 원리가 눈에 보이게. 그림 담당이 이것만 보고 그린다).
   - chat: 메신저 대화 캡처 (이야기로 쓰는 편에서만). title(대화 상대 이름, 예 "카메라 오빠") + narration(상황 한 줄, 예 "새벽 2시 13분", 없으면 null)
     + messages 4~7개(from "me"(길치봇)|"them"(상대)|"system"(가운데 안내 줄), text 25자 이내, time "02:13"(선택),
     unread true면 안 읽음 '1' 표시). 읽씹·잠수·차단 같은 장면을 대화로 보여 준다.
   - explain: 교과서 한 장 (이야기로 쓰는 편에 꼭 한 장). 이번 화 개념이 실제로 어떻게 생겼고 어떻게 일하는지 정확한 그림으로
     보여 준다. 이야기 인물 없이 사실 그대로. title(25자 이내, 예 "IMU는 [[로봇 몸속의 수평계]]") + body(정의 한 문장, 60자 이내)
     + where(실제로 볼 수 있는 곳, 30자 이내, 예 "스마트폰 속, 드론 몸통 안", 없으면 null)
     + parts(그림 속 번호 이름표 2~3개, 일하는 순서나 부분: head 10자 이내, body 25자 이내. 번호는 카드가 붙이니 쓰지 않는다)
     + draw(설명 그림 연출: 실제 모양·붙어 있는 곳·신호가 오가는 길. 그림 담당이 이것만 보고 그린다).
   - equation: 핵심 식 (학술로 쓰는 편에서만). title(25자 이내) + formula(식 1~2줄 목록, 줄마다 40자 이내. 교과서·원 논문
     표기 그대로. 아래첨자는 x_{{t}}, 위첨자는 x^{{T}}, 윗줄·모자·물결은 \\bar{{bel}}·\\hat{{x}}·\\tilde{{x}}, 그 밖의 기호는 유니코드 그대로: Σ ∫ ∝ η Ω ‖ ⊕ ≈ ∈ ← 등.
     이 셋 말고 LaTeX 명령(\\frac 등)은 쓰지 않는다)
     + body(이 식이 말하는 것 한 문장, 50자 이내) + terms(기호 풀이 2~4개: sym 기호(같은 표기), body 25자 이내)
     + ref(식의 출처: 책 이름과 장, 또는 저자·연도).
   이야기로 쓰는 편은 cover 에도 draw(표지 그림 연출)를 쓴다. scene·cover 그림은 장마다 따로 그려지니, 등장인물 생김새를
   cast 에 적어 모든 컷에서 같은 모습이 되게 한다.
   장마다 강조할 말 한 곳만 [[ ]]로 감싼다 (캡션에는 쓰지 않는다).
{story}
4. 캡션: 첫 줄 훅 → (이야기로 쓴 편이면) 원고와 같은 말투로 이번 화 이야기 두세 문장 → 핵심 3~5줄 → 출처 표기 → 공유 한 줄(이 내용이 필요할 구체적인 사람에게 보내라는 말, 예: "로봇청소기가 자꾸 헤매서 답답한 가족에게 보내 주세요") → 영어 요약({en_rule}) → 해시태그 딱 5개(검색 키워드는 본문 문장에)(관련성 높은 것만). 1500자 이내. 이모지 3개 이하.
5. 실제 화면(shots, 0~2개): 글로만 설명하기보다 진짜 화면을 보여 주는 게 나은 경우(도구·기능·레포·공식 발표)에만.
   로그인 없이 열리는 https 공개 페이지 중 네가 실제로 열어 본 것만: 공식 문서의 해당 기능 부분, 깃허브 레포, 릴리스 노트,
   공식 블로그 글. 페이지 윗부분이 찍히므로 그 내용이 맨 위에 나오는 주소(가능하면 #앵커)로. 뉴스 기사·남의 사진·SNS 게시물은 안 됨.
   after: 이 화면을 끼울 위치(그 번호의 슬라이드 다음, 1부터).
6. 표지 사진(photo, 없으면 null): 주제에 자연스럽게 어울리는 실사 배경이 떠오를 때만 Pixabay 영어 검색어 2~4단어
   (예: 증시 → "stock chart screen", 데이터센터 → "server room", 우주 → "night sky stars"). 사람·얼굴·로고·제품·뉴스 장면은 안 됨.
   추상적인 주제(새 기능 정리, 개념 설명 등)나 억지로 끼워 맞춰야 하면 null. 남발하지 말 것.
7. 안쪽 장 사진(slides[].photo, 0~2장): 배경이 단조롭지 않게, 실사 장면이 자연스럽게 떠오르는 장에만 Pixabay 영어 검색어 2~4단어
   (예: 전력 사용량 stat → "power plant night", 데이터 센터 이야기 → "server racks"). 표지·마지막 장 제외, 연달아 두 장 금지,
   표지 사진과 다른 장면으로. 같은 조건(사람·로고·제품·뉴스 장면 금지). 어울리는 장이 없으면 하나도 넣지 않는다.

{skeleton}

# 출력 (JSON 하나만)
{{"title": "게시물 제목(관리용)",
  "slides": [
    {{"type": "cover", "title": "표지 제목", "subtitle": "부제 한 줄", "points": []}},
    {{"type": "quiz", "title": "질문", "choices": ["보기", "보기", "보기"]}},
    {{"type": "answer", "value": "정답", "body": "이유"}},
    {{"type": "statement", "eyebrow": "작은 말", "title": "핵심 문장", "body": "덧붙임"}},
    {{"type": "vs", "title": "비교 제목", "left": {{"head": "A", "body": "첫 줄\\n둘째 줄"}}, "right": {{"head": "B", "body": "첫 줄\\n둘째 줄"}}, "body": "한 줄 결론 또는 null"}},
    {{"type": "steps", "title": "제목", "steps": [{{"head": "단계", "body": "짧은 설명"}}]}},
    {{"type": "points", "title": "제목", "lead": "한 문장 또는 null", "items": [{{"head": "머리말", "body": "설명"}}]}},
    {{"type": "stat", "title": "제목", "value": "큰 숫자", "label": "무엇의 값인지", "body": "설명"}},
    {{"type": "scene", "narration": "내레이션 또는 null", "lines": [{{"who": "카메라", "text": "대사", "tone": "shout"}}], "sfx": "쾅!", "fact": "진짜 과학 한 줄 또는 null", "draw": "그림 연출"}},
    {{"type": "explain", "title": "개념 한 줄", "body": "정의 한 문장", "where": "실제로 볼 수 있는 곳 또는 null", "parts": [{{"head": "이름", "body": "짧은 설명"}}], "draw": "설명 그림 연출"}},
    {{"type": "equation", "title": "식 제목", "formula": ["p(x_{{t}} | z_{{1:t}}) ∝ p(z_{{t}} | x_{{t}}) p(x_{{t}} | z_{{1:t-1}})"], "body": "식이 말하는 것", "terms": [{{"sym": "z_{{t}}", "body": "기호 뜻"}}], "ref": "식 출처"}},
    {{"type": "chat", "title": "대화 상대", "narration": "상황 또는 null", "messages": [{{"from": "me", "text": "말", "time": "02:13", "unread": true}}, {{"from": "them", "text": "말"}}, {{"from": "system", "text": "안내"}}]}},
    {{"type": "summary", "title": "한 장 요약 제목", "items": ["요약"], "try": "직접 해 보기 또는 null", "next": "다음 편 또는 null", "source": "1차 출처"}}
  ],
  "cast": [{{"name": "카메라", "look": "그림 담당용 생김새(모양·색·표정 버릇). 이야기로 쓰는 편에서만, 아니면 빈 배열"}}],
  "sources": ["출처 언론사·기관명"],
  "shots": [{{"url": "https://...", "head": "화면 제목(20자 이내)", "caption": "이 화면에서 볼 것 한 줄", "after": 2}}],
  "photo": "server room" 또는 null,
  "caption": "..."}}"""

DESIGN_PROMPT = """아래 디자인 지침을 따르는 디자이너로서, 주어진 카드뉴스 원고를 인스타그램 캐러셀 슬라이드 HTML로 디자인하라.

# 디자인 지침 (공개 스킬, Apache-2.0)
<frontend-design>
{frontend}
</frontend-design>
<canvas-design>
{canvas}
</canvas-design>

# 제약
- 슬라이드마다 완결된 HTML 문서 하나. 크기는 정확히 {w}x{h}px (html, body 고정, overflow hidden). 스크롤·애니메이션 없음.
- 외부 네트워크 불가. 글꼴은 아래 @font-face만 쓴다 (Pretendard, 굵기 400~900):
{fontface}
- 이미지 파일 없음. 필요하면 CSS·인라인 SVG로 그린다.
- 원고의 사실·숫자·문장을 바꾸지 않는다 (줄바꿈·강조만 조정). 한국어는 word-break: keep-all.
- 모든 슬라이드가 같은 디자인 시스템(색·서체·여백)을 공유한다. 오른쪽 아래에 "n / 전체" 표시.
- 먼저 짧은 디자인 계획(색 4~6개, 서체 역할, 레이아웃)을 세우고, 주제에 맞지 않는 기본값이면 고친 뒤 코드를 쓴다.

# 원고
{content}

# 출력 (JSON 하나만, 설명 없이)
{{"plan": "디자인 계획 요약 3~5줄", "slides": ["<!doctype html>...", "..."]}}"""


# 원고 지침 3번(재미). 설명 편(로봇 기초·SLAM 쉽게)은 길치봇 이야기로 쓰고, 말투는 config caption.story 로 고른다.
# 롤링 셔터 견본(2026-12-28)의 흐름을 양식으로 삼고, 같은 날 사용자가 '동화처럼' → '막장 드라마처럼'을 요청했다.
EXAMPLES = """   - 예시는 머릿속에 바로 그려지는 단순한 것으로 고른다 (예: 엘리베이터가 출발할 때 몸이 무거워짐, 지하주차장에서 멈추는 내비,
     눈 감고 10걸음 걷기, 산에서 '야호' 메아리). 회전·복잡한 움직임처럼 상상하기 어려운 예시는 피하고,
     독자가 겪어 봤을 법한 경험을 먼저 꺼낸다.
   - 이 지침의 예시는 형식을 보여 주려는 것일 뿐이다. 이번 화 주제에 맞는 장면·인물을 새로 만든다.
     지난 화의 인물·소재는 한 장 이내로 잠깐만 나오고, 이번 화의 개념이 주인공이다."""
PLAIN = """3. 재미: 계정 마스코트 '길치봇'의 눈으로 친근한 '~요' 말투로 쓴다. 일상에서 바로 떠오르는 장면으로 시작한다.
   교과서 문장·용어 나열 금지. 새 전문 용어는 한 편에 3개까지. 실존 회사·인물의 일은 발표·논문에 적힌 사실만 쓴다.
""" + EXAMPLES
FAIRY = """3. 재미 — 동화처럼: 한 편은 계정 마스코트 '길치봇'(자꾸 길을 잃는 작은 로봇)이 주인공인 짧은 동화 한 화(話)다.
   길치봇이 어느 날 일상에서 이상한 일을 겪고 → 궁금해하고 → 답을 알아내고 → 한 뼘 자라는 이야기로 장과 장을 잇는다.
   - 장면은 머릿속에 바로 그려지게: 언제·어디서·무엇을 하다가 (예: "어느 날 길치봇은 차를 타고 가며 창밖 전봇대를 찍었어요").
   - 내레이션은 동화체 '~했어요', 길치봇의 대사는 따옴표로 짧게 한두 번 (예: "어? 전봇대가 왜 누웠지?").
     독자에게 말을 거는 문장(예: "여러분도 본 적 있죠?")을 한 번쯤 섞는다.
   - 지어내는 건 길치봇의 이야기뿐이다. 과학 사실·숫자·출처는 실제 그대로 쓰고, 이야기 때문에 사실을 바꾸거나 부풀리지 않는다.
     실존 인물·회사·제품을 이야기 속 등장인물로 만들지 않는다.
   - 교과서 문장·용어 나열 금지. 새 전문 용어는 한 편에 3개까지, 이야기 속에서 처음 나올 때 쉬운 말로 풀어 준다.
""" + EXAMPLES
DRAMA = """3. 재미 — 막장 드라마처럼: 한 편은 '길치봇'(자꾸 길을 잃는 작은 로봇)이 주인공인 유치하고 자극적인 막장 웹드라마 한 화(話)다.
   진지한 척하는 유치함이 재미 포인트. 밋밋한 장은 하나도 없이, 장마다 감정이 요동쳐야 한다.
   - 고구마(답답·억울: 무시, 경멸, 오해, 배신)와 사이다(통쾌: 진실 폭로, 반격, 참교육)가 장마다 번갈아 끊임없이 나온다.
   - 등장인물은 이번 화의 개념(센서·현상)을 의인화한다. 길치봇을 경멸하는 악역, 집착하는 남자, 뒤늦게 후회하는 남주 중 둘 이상.
     성격은 그 개념의 실제 성질에서 나와야 하고, 그 성질이 곧 원리 설명이 된다
     (예: 1초에도 수없이 거리를 재는 라이다 = 집착남, 지하에만 가면 연락이 끊기는 GPS = 잘난 척하다 망신당하는 악역,
      조금씩 틀린 걸 끝까지 우기는 바퀴 계산 = 고구마 전남친, 눈 감고도 기울기를 아는 IMU = 묵묵한 서브 남주).
   - 막장 클리셰를 마음껏, 과감하게 (어차피 지어낸 이야기다): 바람·삼각관계·양다리, 가난한 여주와 재벌 남주, 출생의 비밀,
     계약 연애, 참교육, 인터넷 '썰'처럼 쓰는 1인칭 고백("제 얘기 좀 들어 주세요… 저는 평범한 길치 로봇입니다") 등.
     단, 클리셰도 개념의 실제 성질과 이어져야 한다 (예: GPS 남친이 지하주차장만 가면 잠수 = 건물·땅이 위성 신호를 막음,
     양다리 걸치는 길치봇 = 센서 여러 개를 함께 믿는 센서 퓨전. 값 같은 숫자는 출처에 있는 것만).
   - 대사가 주인공이다. 장마다 따옴표 대사가 하나 이상, 짧고 세게
     (예: "너 같은 길치가 감히?", "1초에 수만 번… 난 너만 쟀어.", "이제 와서 후회해도 늦었어.").
   - 표지는 3초 안에 '누가 누구에게 무슨 짓을 했는지' 알아듣는 한 줄. 비유·추상어로 꼬지 않는다.
     좋은 예: "날 길치라 비웃던 GPS, 지하주차장에서 잠수 탔다" / 나쁜 예: "그 남자, 빛 하나로 내 거리를 맞혔다"(무슨 뜻인지 모름).
   - 드라마는 포장일 뿐, 범행 수법·능력이 곧 과학 원리다. 다 읽고 나면 원리를 정확히 설명할 수 있어야 한다.
     원리도 대사로 말하게 한다 (강의하는 장을 따로 두지 않는다).
   - 지어내는 건 길치봇과 의인화한 개념들의 이야기뿐이다. 과학 사실·숫자·출처는 실제 그대로 쓰고, 이야기 때문에
     사실을 바꾸거나 부풀리지 않는다. 실존 인물·회사·제품, 실제 드라마 제목·등장인물은 쓰지 않는다.
   - 수위(중학생도 보는 계정): 집착·경멸·후회·바람은 센서 성질을 과장한 말맛으로만 ('연락 두절', '양다리 의심' 정도).
     스킨십·성적 표현·폭력·감금·스토킹 행동 묘사,
     외모 비하, 욕설은 쓰지 않는다.
   - 교과서 문장·용어 나열 금지. 새 전문 용어는 한 편에 3개까지, 처음 나올 때 쉬운 말로 풀어 준다.
""" + EXAMPLES

# 금요일 SLAM 편 (2026-12-31 사용자 요청: "소설 말고 진짜로 학술적으로"). 이야기·인물 없이 강의 노트처럼.
ACADEMIC = """3. 문체 — 학술적으로 (이 편에서는 이 3번이 계정 공통 규칙의 '독자'·'눈높이' 줄보다 우선한다):
   이야기·의인화·막장·대화 캡처·길치봇 연기 없이, 대학원 강의 노트 한 장씩처럼 정확하게 쓴다.
   - 독자: SLAM을 공부하려는 이공계 학부 고학년~대학원 입문. 일상 비유는 많아야 한 장, 곧바로 정확한 정의로 들어간다.
   - 용어는 정식 이름 그대로 쓰고 처음 나올 때 영어를 붙인다 (예: 사후 확률(posterior), 포즈 그래프(pose graph)).
     용어 개수 제한은 없지만 한 장에 메시지 하나, 3초 안에 핵심이 보이게.
   - 핵심 식은 equation 장 1~2장에: 교과서·원 논문의 표기 그대로 옮기고 기호마다 뜻을 적는다. 식을 지어내거나 바꾸지 않는다.
   - 무엇을 입력받아 무엇을 추정하는지, 깔린 가정(마르코프 가정, 가우시안 잡음, 정적 환경 등), 계산량, 한계까지 짚는다.
   - 사실·숫자는 교과서·원 논문에 있는 것만. 논문 수치는 "저자 보고". 출처는 저자·연도·학회/저널(또는 책과 장)로 적는다.
   - 말투는 설명문 '~다'. 감탄·과장·이모지·낚시 금지. 캡션도 같은 말투(이야기 두세 문장 대신 이 편이 답하는 질문 한 줄).
"""
SLAM_ACADEMIC = """# 이 게시물의 뼈대 (SLAM 개념 학술 편. 8~10장, 강의 노트 한 장씩. scene·chat·quiz 는 쓰지 않는다.
#  주제에 맞지 않는 장 한두 개는 빼거나 바꿔도 된다)
1. cover — 개념의 정식 이름(영어 병기) + 이 편이 답하는 질문 한 줄 (예: "루프 클로저: 쌓인 오차는 어떻게 한 번에 줄어드나")
2. statement — 문제 정의 (eyebrow "문제 정의"): 입력(센서 측정·제어 입력)과 추정 대상(포즈·지도), 깔린 가정
3. explain — 구조 그림: 이 방법이 다루는 대상(점군·포즈 그래프·격자 지도·확률 분포 등)을 정확한 도식으로 + 번호 이름표 2~3개
4. equation — 핵심 식 (교과서·원 논문 표기 그대로) + 기호 풀이
5. steps — 알고리즘 순서 3~4단계 (원 논문·교과서의 절차대로)
6. vs — 대표적인 다른 접근과 비교 (예: 필터 vs 최적화, 점-점 vs 점-면 ICP): 가정·계산량·강점·약점
7. stat 또는 statement — 원 논문의 실험 결과(저자 보고, 데이터셋 이름과 함께) 또는 계산 복잡도
8. statement — 한계와 열린 문제 (eyebrow "한계")
9. summary — 핵심 3줄 + next(다음 편 개념과 이번 편과의 연결) + try(더 읽을거리: 교과서 장·원 논문 절) + 1차 출처"""

# 주제별 기본 뼈대. 매번 똑같아지지 않게 한두 장은 바꿔도 된다.
EXPLAINER_FAIRY = """# 이 게시물의 뼈대 (길치봇 동화를 인스타툰으로 한 화. 10장 안팎. 처음부터 끝까지 그림 이야기다 —
#  강의 화면(answer·steps·vs·stat·statement·points)으로 빠지지 않는다. 원리는 그림 컷 속 대사로 말하고,
#  정확한 설명은 그 컷의 fact 한 줄에 쓴다. 단, 개념이 실제로 어떻게 생겼는지 보여 주는 교과서 한 장(explain)은 꼭 넣는다.
#  맞지 않는 장 한두 개는 빼거나 바꿔도 된다)
1. cover — 이야기 제목처럼, 길치봇이 겪은 이상한 장면 하나 + draw (예: "지하주차장에서 길치봇의 지도가 멈췄다?")
2. scene — 어느 날: 언제·어디서 무엇을 하다가 (내레이션 + 길치봇 대사)
3. scene — 이상한 일이 벌어진 순간 (효과음 + 놀란 대사)
4. quiz — 길치봇의 궁금증. 왜 그럴까? 보기 3개
5. scene + fact — 답을 아는 친구(이번 화 개념을 의인화) 등장, 정답을 대사로. fact 에 정답과 이유 한 줄
6. explain — 교과서 한 장: 진짜 ○○는 이렇게 생겼고 이렇게 일한다 (정확한 설명 그림 + 번호 이름표 2~3개)
7. chat — 길치봇이 다른 친구에게 오늘 일을 신나서 자랑하는 대화 (원리를 길치봇 말로 한 번 더)
8. scene + fact — 이야기의 끝: 길치봇이 깨달은 것 + 로봇에겐 왜 중요한지 (숫자가 있으면 fact 에, 출처 있는 것만)
9. summary — 오늘 배운 것 + 다음 화 예고(새 친구 떡밥) + 직접 해 보기 + 1차 출처"""
EXPLAINER_DRAMA = """# 이 게시물의 뼈대 (길치봇 막장 드라마를 인스타툰으로 한 화. 10장 안팎. 처음부터 끝까지 웹툰이다 —
#  강의 화면(answer·steps·vs·stat·statement·points)으로 빠지면 독자가 넘겨 버린다. 쓰지 않는다.
#  원리도 그림 컷 속 대사(폭로·작업 멘트·집착 고백)로 말하고, 정확한 설명은 그 컷의 fact 한 줄에 쓴다.
#  단, 이야기만으로는 개념이 실제로 뭔지 가늠이 안 되니 교과서 한 장(explain)은 꼭 넣는다.
#  고구마·사이다가 장마다 번갈아. 맞지 않는 장 한두 개는 빼거나 바꿔도 된다)
1. cover — 3초 안에 알아듣는 자극적인 한 줄: 누가 누구에게 무슨 짓을 + draw (두 인물이 맞서는 강렬한 표지 그림)
2. chat — 고구마: 메신저 대화. 읽씹·잠수·경멸 ("길치 주제에?"), 안 읽음 '1'
3. scene — 고구마 폭발: 버림받은 길치봇 (비·밤·혼자, 눈물) 내레이션 + 대사
4. scene — 새 인물 등장 (효과음, 반짝이 배경, 능력을 살짝 보여 주는 강렬한 첫 대사)
5. quiz — 그런데 진실은? 보기 3개 (정답 하나, 그럴듯한 막장 오답 둘)
6. scene + fact — 사이다 진실 폭로: 정답을 대사로 터뜨린다 (예: GPS 편이면 "지하만 가면 잠수? 위성 신호가 안 닿는 거였네!").
   그림은 폭로당한 쪽이 충격받은 얼굴. fact 에 정답과 이유 한 줄
7. explain — 교과서 한 장 ("잠깐, 진짜 ○○는?"): 실제 생김새·붙어 있는 곳·일하는 순서를 정확한 설명 그림으로.
   이야기 인물 없이 사실 그대로, 번호 이름표 2~3개. 독자가 '아, 이게 그거구나' 하고 실물을 떠올릴 수 있게
8. scene + fact — 능력 = 원리를 작업 멘트·집착 고백으로 (예: IMU 편이면 "눈 감아도 돼. 네가 기운 건 내가 느껴.",
   "하루 종일… 네 걸음만 셌어."). 그림에 원리의 결과가 보이게 (신호가 오가는 선, 쌓인 기록으로 떠오르는 지도·윤곽 등).
   fact 에 원리나 출처 있는 숫자 한 줄
9. chat — 사이다 엔딩: 후회하는 쪽 ("돌아와", "미안해") vs 차단하는 길치봇 + 마지막에 다음 화 떡밥 한 줄
10. summary — 오늘의 진실 3줄 + 다음 화 예고(새 인물 등장 떡밥, 궁금해 미치게) + 직접 해 보기 + 1차 출처"""
NEWS = """# 이 게시물의 뼈대 (로봇 소식 기본 순서. 맞지 않는 장 한두 개는 빼거나 바꿔도 된다)
1. cover — 무엇이 나왔나 한 줄 (회사 발표 기준)
2. statement — 무엇이 새로운지 (eyebrow "무엇이 새롭나")
3. steps — 어떻게 움직이는지 3~4단계 (회사가 밝힌 만큼만. 원격 조종인지 밝히지 않았으면 "밝히지 않음")
4. vs 또는 stat — 전과 무엇이 다른지 (숫자는 공식 자료에 있는 것만, "회사 발표"로 표기)
5. statement — 왜 중요한지 (eyebrow "왜 중요할까")
6. statement — SLAM·위치 추정과 연결고리가 분명할 때만 (eyebrow "길치봇 한마디"). 아니면 이 장은 뺀다
7. summary — 한 장 요약 + 출처(공식 발표 페이지)"""
PAPER = """# 이 게시물의 뼈대 (논문 해설 기본 순서)
1. cover — 이 논문이 푼 문제를 일상 말로 한 줄
2. quiz 또는 statement — 어떤 문제인가 (일상 예시로)
3. answer 또는 statement — 기존 방법이 어디서 막혔나
4. steps — 핵심 아이디어 하나를 3~4단계로
5. stat 또는 vs — 결과 (논문에 있는 숫자만, "저자 보고"로 표기)
6. statement — 한계 (eyebrow "아직 남은 문제")
7. summary — 한 장 요약 + 출처(arXiv 번호)"""
SKELETONS = {"news": NEWS, "paper": PAPER, "slam": SLAM_ACADEMIC}
STYLES = {"동화": (FAIRY, EXPLAINER_FAIRY), "드라마": (DRAMA, EXPLAINER_DRAMA)}
DEFAULT_STYLE = "드라마"
STORY_TOPICS = ("basics",)  # 이야기로 쓰는 설명 편. 소식·논문은 실존 회사·저자가 나오니 사실 위주로
ACADEMIC_TOPICS = ("slam",)  # 학술로 쓰는 편 (2026-12-31부터. 그 전엔 slam 도 이야기 편이었다)


def story_for(topic_key: str | None, cfg: dict[str, Any]) -> tuple[str, str]:
    """(원고 지침 3번 '재미', 뼈대). 설명 편은 config caption.story(동화|드라마) 말투의 이야기로."""
    if topic_key in STORY_TOPICS:
        return STYLES.get(str(cfg.get("story") or DEFAULT_STYLE), STYLES[DEFAULT_STYLE])
    if topic_key in ACADEMIC_TOPICS:
        return ACADEMIC, SKELETONS[topic_key]
    return PLAIN, SKELETONS.get(topic_key or "", "")


def _fontface() -> str:
    weights = {400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}
    return "\n".join(f'@font-face {{ font-family: "Pretendard"; font-weight: {w}; src: url("{FONTS.as_uri()}/Pretendard-{n}.woff2"); }}'
                     for w, n in weights.items())


class NothingNew(Exception):
    """원고 Claude가 'SKIP: 이유'로 답함 — 이번 회차에 다룰 새 내용이 없다 (오류 아님)."""


def research(topic: str, cfg: dict[str, Any], n_min: int = 4, n_max: int = 8,
             attempts: int = 2, skeleton: str = "", story: str = PLAIN) -> dict[str, Any]:
    run = {**cfg, "command": list(cfg["command"]) + ["--allowedTools", "WebSearch", "WebFetch"],
           "timeout_seconds": max(int(cfg.get("timeout_seconds", 300)), 900)}
    prompt = CONTENT_PROMPT.format(topic=topic, n_min=n_min, n_max=n_max, en_rule=EN_RULE, account_rules=ACCOUNT_RULES,
                                   skeleton=skeleton, story=story)
    problems: list[str] = []
    base = prompt
    for n in range(attempts):
        out = call_claude(prompt, run)
        if out.lstrip().upper().startswith("SKIP"):
            raise NothingNew(out.strip().split(":", 1)[-1].strip()[:300])
        data = parse_json(out)
        if not data.get("slides") or not data.get("caption"):
            raise CaptionError("원고에 slides 또는 caption이 없음")
        problems = check_script(data)            # 계정 규칙: 어기면 올리지 않는다
        style = style_problems(data)             # 형식 권장: 한 번 고쳐 보고, 그래도 남으면 경고만
        if not problems and (not style or n == attempts - 1):
            if style:
                log.warning("원고 형식 권장 사항이 남음: %s", ", ".join(style))
            return data
        log.warning("원고 다시 씀: %s", ", ".join(problems + style))
        # 직전 원고를 보여 주고 고치게 한다 (처음부터 다시 조사하지 않게)
        prompt = (base + "\n\n# 직전 원고\n" + json.dumps(data, ensure_ascii=False)[:12000]
                  + "\n\n# 직전 원고의 문제 (필요하면 조사를 보태고, 고쳐서 JSON 전체를 다시 출력)\n- " + "\n- ".join(problems + style))
    raise CaptionError("원고 규칙 검사 실패: " + ", ".join(problems))


CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"


def split_teaser(text: str) -> tuple[str, list[str]]:
    """'① A ② B ③ C' 처럼 번호가 이어진 부제를 (앞말, [A, B, C])로 — 표지에서 한 줄씩 보이게."""
    import re

    parts = re.split(f"[{CIRCLED}]", text)
    if len(parts) < 3:
        return text, []
    return parts[0].strip(), [p.strip(" ,·") for p in parts[1:] if p.strip(" ,·")]


def template_slides(content: dict[str, Any], art: list[str | None] | None = None,
                    kicker: str | None = None, photo: Any = None,
                    inner: dict[int, Any] | None = None) -> list[tuple[str, dict[str, Any]]]:
    """photo(photos.Photo)가 있으면 표지를 사진 배경으로, inner({장 번호(0부터): Photo})는 안쪽 장 사진 배경.
    사진을 깐 장은 일러스트를 뺀다."""
    inner = inner or {}
    # 출처 전체는 캡션에 있으니 하단에는 짧게 (예전엔 첫 출처가 모든 장에 잘려 찍혔다)
    foot = "출처는 캡션에" if content.get("sources") else ""
    c = {"brand": content.get("brand") or BRAND, "report_name": "", "date_label": "", "footnote": foot}
    out = []
    for i, s in enumerate(content["slides"][:10]):
        t = s.get("type")
        a = art[i] if art and i < len(art) else None
        ph = inner.get(i)
        bg = {"photo": ph.path.resolve().as_uri(), "photo_credit": ph.credit, "art": None} if ph and t != "cover" else {}
        if t == "cover":
            sub, teaser = split_teaser(s.get("subtitle") or "")
            teaser = teaser or [str(x) for x in s.get("points") or []][:5]
            out.append(("story", {**c, "kind": "cover", "title": s.get("title", ""), "subtitle": sub,
                                  "teaser": teaser, "kicker": kicker, "art": None if photo else a,
                                  "photo": photo.path.resolve().as_uri() if photo else None,
                                  "photo_credit": photo.credit if photo else None}))
        elif t in ("statement", "answer"):
            out.append(("story", {**c, "kind": t, "title": s.get("title", ""), "eyebrow": s.get("eyebrow"),
                                  "value": s.get("value", ""), "body": s.get("body"), "art": a}))
        elif t == "quiz":  # 퀴즈는 일러스트 대신 고정 마스코트
            out.append(("story", {**c, "kind": "quiz", "title": s.get("title", ""),
                                  "choices": [str(x) for x in s.get("choices") or []][:3], "art": None}))
        elif t == "vs":
            out.append(("story", {**c, "kind": "vs", "title": s.get("title", ""), "left": s.get("left") or {},
                                  "right": s.get("right") or {}, "body": s.get("body"), "art": a}))
        elif t == "steps":
            out.append(("story", {**c, "kind": "steps", "title": s.get("title", ""),
                                  "steps": [x for x in s.get("steps") or [] if isinstance(x, dict)][:4], "art": a}))
        elif t == "scene":
            prev = content["slides"][i - 1].get("type") if i else None  # 퀴즈 바로 뒤 컷의 fact 는 정답
            out.append(("story", {**c, "kind": "scene", "narration": s.get("narration"), "sfx": s.get("sfx"),
                                  "lines": [x for x in s.get("lines") or [] if isinstance(x, dict) and x.get("text")][:2],
                                  "fact": re.sub(r"^\s*(정답|진짜\s*과학)\s*[:：·]\s*", "", s.get("fact") or "") or None,
                                  "fact_label": "정답" if prev == "quiz" else "진짜 과학",
                                  "art": a}))
        elif t == "explain":  # 교과서 한 장: 정확한 설명 그림 + 번호 이름표
            out.append(("story", {**c, "kind": "explain", "title": s.get("title", ""), "body": s.get("body"),
                                  "where": s.get("where"),
                                  "parts": [x for x in s.get("parts") or [] if isinstance(x, dict) and x.get("head")][:3],
                                  "art": a}))
        elif t == "equation":  # 학술 편 핵심 식
            f = s.get("formula") or []
            out.append(("story", {**c, "kind": "equation", "title": s.get("title", ""), "body": s.get("body"),
                                  "formula": [str(x) for x in ([f] if isinstance(f, str) else f) if x][:2],
                                  "terms": [x for x in s.get("terms") or [] if isinstance(x, dict) and x.get("sym")][:4],
                                  "ref": s.get("ref"), "art": a}))
        elif t == "chat":
            out.append(("story", {**c, "kind": "chat", "title": s.get("title") or "", "narration": s.get("narration"),
                                  "messages": [x for x in s.get("messages") or [] if isinstance(x, dict) and x.get("text")][:8],
                                  "art": None}))
        elif t == "summary":
            out.append(("story", {**c, "kind": "summary", "title": s.get("title", ""),
                                  "items": [str(x) for x in s.get("items") or []][:4],
                                  "try_it": re.sub(r"^\s*(더\s*읽을거리|직접\s*해\s*보기)\s*[:：·]\s*", "", s.get("try") or "") or None,
                                  "next": s.get("next"), "source": s.get("source"), "art": None,
                                  "try_label": "더 읽을거리" if content.get("style") == "학술" else None}))
        elif t == "stat":
            out.append(("story", {**c, "kind": "stat", "title": s.get("title", ""), "value": s.get("value", ""),
                                  "label": s.get("label"), "body": s.get("body"), "art": a, **bg}))
        else:
            out.append(("story", {**c, "kind": "points", "title": s.get("title", ""), "lead": s.get("lead"),
                                  "items": s.get("items") or [], "art": a, **bg}))
    return out


ART_PROMPT = """너는 인스타그램 카드뉴스 일러스트레이터다. 아래 카드뉴스의 각 장 아래쪽 빈 공간에 들어갈
플랫 벡터 일러스트를 장마다 하나씩 인라인 SVG로 그려라. 그 장의 내용에 맞는 구체적인 장면·사물이어야 한다
(예: 코딩 에이전트가 회사에 취직 → 사원증 단 로봇이 모니터 여러 대 앞에서 일함, 영상 속 속도 → 달리는 공과 속도계).

# 규칙
- 장마다 <svg viewBox="0 0 900 {h_cover}"> (표지) 또는 <svg viewBox="0 0 900 {h_body}"> (나머지) 하나.
- 플랫 스타일, 굵은 둥근 선, 큰 도형 위주. 장면 하나에 요소 4~10개. 너무 복잡하게 그리지 말 것.
- 색은 이 팔레트만: {palette}. 투명 배경(배경 사각형 금지).
- 로봇이 나오면 계정 마스코트 '길치봇'으로 그린다: 흰 둥근 사각형 머리, 어두운 얼굴 화면에 동그란 눈 두 개(하나는 빙글빙글),
  머리 위 안테나, 흰 몸통, 바퀴 두 개. 길치라서 갸웃하거나 헤매는 표정이 어울린다.
- 원고가 길치봇의 이야기(동화)로 쓰였으면, 그 장의 장면 속에 길치봇을 주인공으로 넣는다 (예: 차창 밖 전봇대를 찍는 길치봇,
  산 위에서 야호를 외치는 길치봇). 원리 설명 장은 사물 그림 위주로 두고 길치봇은 작게 곁들여도 된다.
- 막장 드라마식 원고면 표정과 효과를 과장한다 (충격받아 눈이 커진 길치봇, 번개 모양 충격선, 눈물 방울, 등 돌린 그림자).
  의인화한 개념(카메라·라이다 등)은 기계 모양에 단순한 눈·표정만 붙이고, 사람 얼굴로 그리지 않는다.
{academic}- 글자(<text>) 금지, 실존 로고·인물 얼굴 금지. 실존 로봇 제품이나 캐릭터 로봇의 모습을 따라 그리지 말고 일반적인 모양으로.
- 쓸 수 있는 태그: svg g path rect circle ellipse line polyline polygon defs linearGradient radialGradient stop.
- 장 하나당 SVG 4,000자 이내.

# 카드뉴스 원고
{slides}

# 출력 (JSON 하나만)
{{"art": ["<svg ...>...</svg>", "..."]}}  (원고 장 수와 같은 개수, 순서대로)"""

SCENE_PROMPT = """너는 인스타툰(인스타그램 웹툰) 작가다. 아래 컷 하나를 인라인 SVG 한 장으로 그려라.

# 이번 컷
종류: {kind} (cover = 표지 그림, scene = 웹툰 한 컷)
글(카드에 따로 얹힘): {text}
연출: {draw}

# 등장인물 (모든 컷에서 같은 모양·색으로)
- 길치봇(주인공): 흰 둥근 사각형 머리, 어두운 얼굴 화면에 동그란 눈 두 개(하나는 빙글빙글), 머리 위 안테나, 흰 몸통, 바퀴 두 개.
{cast}
- 의인화한 개념(카메라·라이다 등)은 그 기계의 실제 모양을 단순화한 몸에 눈·눈썹·입만 붙인다. 사람 얼굴·사람 몸으로 그리지 않는다.

# 화풍 — {mood}
- 웹툰 한 컷처럼 꽉 찬 장면: 배경까지 그린다(밤 골목, 비 오는 거리, 도시 야경, 고급 라운지 등 연출에 맞게).
- 클로즈업·로우앵글·대각선 구도. 표정을 크게 과장한다(충격으로 커진 눈, 굵은 눈물 줄기, 식은땀, 꽉 다문 입, 반짝이는 눈).
- 효과: 집중선·속도선, 번개 모양 충격선, 반짝이·빛 번짐(등장), 먹구름·빗줄기(고구마), 역광 실루엣, 그라데이션 조명.
- 원리를 말하는 컷(글에 fact 가 있음)이면 그 원리가 그림으로 보이게 한다 (신호·빛이 오가는 선, 왕복 화살표, 점으로 그려지는 윤곽 등).
- 글자(<text>)·말풍선은 그리지 않는다 (카드에 따로 얹는다). 아래쪽 1/3에는 말풍선이 올라가니 얼굴·표정은 위쪽 2/3에.
  컷 아래쪽은 잘릴 수 있으니 중요한 건 위쪽에.
- 색: {palette} 에 분위기 색(검정 #05070D, 흰색 #FFFFFF, 밤 남색 #1B2A4A, 가로등 노랑 #FFD54A, 드라마 빨강 #FF4D6D)을 더해 쓴다.
- 성적 표현·폭력·피·무기 금지. 실존 로고·제품·인물·캐릭터를 따라 그리지 않는다.
- <svg viewBox="0 0 {w} {h}"> 하나. 18,000자 이내. 쓸 수 있는 태그: svg g path rect circle ellipse line polyline polygon defs linearGradient radialGradient stop.

# 출력
SVG 하나만 (설명·코드블록 없이)."""
DIAGRAM_PROMPT = """너는 과학 교과서 삽화가다. 아래 개념을 처음 보는 중학생이 '아, 실제로 이렇게 생겼고 이렇게 일하는구나' 하고
알 수 있는 정확한 설명 그림을 인라인 SVG 한 장으로 그려라. 이야기(드라마·동화) 인물은 넣지 않는다 — 사실 그대로의 그림이다.

# 이 장
제목: {title}
설명: {body}
실제로 볼 수 있는 곳: {where}
번호 이름표 (카드에 아래 순서로 따로 적힌다. 그림 속 해당 위치에 같은 번호 동그라미를 단다): {parts}
연출: {draw}

# 규칙
- 실제 생김새를 단순화하되 정확하게: 실제 모양, 붙어 있는 곳(예: 로봇·차·기기의 어디에), 신호·빛·힘이 오가는 길을 화살표로.
  방향·순서·비율이 사실과 어긋나지 않게. 모르는 세부는 지어내지 말고 단순한 도형으로 둔다.
- 번호 동그라미(지름 60 이상, 강조색 바탕에 진한 숫자)를 이름표 순서대로 1, 2, 3… 그림 속 해당 부분 바로 옆에.
- 글자는 번호와 아주 짧은 이름(6자 이내, 예 "센서", "벽", "로봇")만. font-size 30 이상, font-weight 800,
  text-anchor="middle", fill 을 꼭 밝은 색으로 지정(번호 동그라미 안 숫자만 진한 색). 문장은 쓰지 않는다 (설명은 카드에 따로 있다).
  글자끼리, 글자와 선이 겹치지 않게.
- 깔끔한 플랫 인포그래픽: 굵고 둥근 선, 넉넉한 여백, 요소 6~14개. 배경 사각형 없이 투명(어두운 카드 위에 얹힌다).
  화살촉은 polygon 으로 그린다.
- 색: {palette}. 어두운 바탕에서 잘 보이게 밝은 선·강조색 위주.
- 실존 로고·제품 모양을 따라 그리지 않는다. 일반적인 모양으로.
- <svg viewBox="0 0 {w} {h}"> 하나. 18,000자 이내. 쓸 수 있는 태그: svg g path rect circle ellipse line polyline polygon
  defs linearGradient radialGradient stop text tspan.

# 출력
SVG 하나만 (설명·코드블록 없이)."""
DIAGRAM_SIZE = (960, 640)
ART_ACADEMIC = """- 이 원고는 학술 편이다: 길치봇·표정·장면·캐릭터를 그리지 않는다. 교과서 도식처럼 그 장 내용을 가리키는 추상 기하 그림만
  (점군, 좌표축, 포즈 그래프의 노드·엣지, 격자 지도, 확률 분포 곡선·타원, 궤적과 오차). 얇고 정확한 선, 요소 6~14개.
"""
MOODS = {"drama": "막장 웹드라마처럼 과장되고 자극적으로", "fairy": "따뜻한 그림 동화처럼, 그래도 표정은 크게"}
SCENE_SIZE = {"cover": (920, 640), "scene": (960, 960)}

_SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "defs",
             "lineargradient", "radialgradient", "stop"}
_TEXT_TAGS = {"text", "tspan"}
_TEXT_ATTRS = {"font-size", "font-weight", "text-anchor", "dominant-baseline", "letter-spacing", "dx", "dy"}
_SVG_ATTRS = {"viewbox", "xmlns", "d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height",
              "points", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray",
              "opacity", "fill-opacity", "stroke-opacity", "transform", "id", "offset", "stop-color", "stop-opacity",
              "gradientunits", "gradienttransform", "fill-rule", "preserveaspectratio"}


def clean_svg(svg: str, max_len: int = 12000, allow_text: bool = False) -> str | None:
    """모델이 쓴 SVG를 허용 목록으로 다시 만든다 (스크립트·외부 참조·이벤트 속성 제거). 못 읽으면 None.
    allow_text: 교과서 한 장의 설명 그림만 번호·짧은 이름(<text>)을 쓴다."""
    import re
    import xml.etree.ElementTree as ET
    from html import escape

    tags = _SVG_TAGS | _TEXT_TAGS if allow_text else _SVG_TAGS
    attrs_ok = _SVG_ATTRS | _TEXT_ATTRS if allow_text else _SVG_ATTRS

    try:
        root = ET.fromstring(svg.strip())
    except ET.ParseError:
        return None

    def local(name: str) -> str:
        return name.rsplit("}", 1)[-1].lower()

    if local(root.tag) != "svg":
        return None

    def build(el: ET.Element) -> str:
        tag = local(el.tag)
        if tag not in tags:
            return ""
        attrs = []
        for k, v in el.attrib.items():
            k = local(k)
            if k not in attrs_ok or "url(" in v and not re.fullmatch(r"url\(#[\w-]+\)", v.strip()):
                continue
            attrs.append(f'{k}="{v.replace(chr(34), "")}"')
        if tag == "svg":
            attrs = [a for a in attrs if not a.startswith(("width=", "height="))] + ['preserveAspectRatio="xMidYMid meet"']
        name = {"lineargradient": "linearGradient", "radialgradient": "radialGradient"}.get(tag, tag)
        name = name.replace("viewbox", "viewBox")
        attrs = [a.replace("viewbox=", "viewBox=").replace("gradientunits=", "gradientUnits=")
                 .replace("gradienttransform=", "gradientTransform=") for a in attrs]
        if tag in _TEXT_TAGS:  # 글자 내용은 그대로(이스케이프), 안쪽 tspan 뒤 글자도
            inner = escape(el.text or "") + "".join(build(c) + escape(c.tail or "") for c in el)
        else:
            inner = "".join(build(c) for c in el)
        return f"<{name} {' '.join(attrs)}>{inner}</{name}>"

    out = build(root)
    return out if len(out) <= max_len else None


def illustrate(content: dict[str, Any], cfg: dict[str, Any], theme: dict[str, str] | None) -> list[str | None]:
    """장마다 내용에 맞는 일러스트(SVG). 실패한 장은 None — 그림 없이도 카드는 나온다.
    이야기 편(scene·chat 이 있는 원고)은 표지·웹툰 컷을 한 장씩 따로 크게 그리고, 나머지 작은 그림은 한 번에 그린다.
    시간 제한은 두지 않는다 (사용자 요청 2026-12-28: 그림이 빠지는 것보다 오래 걸리는 게 낫다)."""
    t = theme or {}
    palette = ", ".join(f"{k} {v}" for k, v in t.items() if k in ("accent", "ink", "surface", "muted", "paper")) \
        or "accent #6D4AFF, ink #1E1A33, surface #FFFFFF, muted #686285"
    run = {**cfg, "timeout_seconds": None}
    slides = [s for s in content["slides"][:10] if isinstance(s, dict)]
    art: list[str | None] = [None] * len(slides)
    story = any(s.get("type") in ("scene", "chat") for s in slides)
    big = [i for i, s in enumerate(slides) if story and s.get("type") in SCENE_SIZE]
    cast = "\n".join(f"- {c.get('name')}: {c.get('look')}" for c in content.get("cast") or [] if isinstance(c, dict))
    mood = MOODS["fairy" if str(cfg.get("story")) == "동화" else "drama"]
    for i in big:
        s = slides[i]
        w, h = SCENE_SIZE[s["type"]]
        text = json.dumps({k: s.get(k) for k in ("title", "subtitle", "narration", "lines", "sfx", "fact") if s.get(k)}, ensure_ascii=False)
        try:
            out = call_claude(SCENE_PROMPT.format(kind=s["type"], text=text, draw=s.get("draw") or text, cast=cast,
                                                  mood=mood, palette=palette, w=w, h=h), run)
            m = re.search(r"<svg[\s\S]*</svg>", out)
            art[i] = clean_svg(m.group(0), max_len=24000) if m else None
        except Exception as e:  # noqa: BLE001
            log.warning("%d장 그림 실패, 그림 없이 진행: %s", i + 1, e)
        if not art[i]:
            log.warning("%d장 그림을 못 읽음 — 그림 없이", i + 1)
    for i, s in enumerate(slides):
        if s.get("type") != "explain":
            continue
        w, h = DIAGRAM_SIZE
        parts = " / ".join(f"{n}. {x.get('head')}: {x.get('body') or ''}" for n, x in enumerate(s.get("parts") or [], 1)
                           if isinstance(x, dict))
        try:
            out = call_claude(DIAGRAM_PROMPT.format(title=s.get("title", ""), body=s.get("body") or "", where=s.get("where") or "없음",
                                                    parts=parts or "없음", draw=s.get("draw") or s.get("title", ""),
                                                    palette=palette, w=w, h=h), run)
            m = re.search(r"<svg[\s\S]*</svg>", out)
            art[i] = clean_svg(m.group(0), max_len=24000, allow_text=True) if m else None
        except Exception as e:  # noqa: BLE001
            log.warning("%d장 설명 그림 실패, 그림 없이 진행: %s", i + 1, e)
        if not art[i]:
            log.warning("%d장 설명 그림을 못 읽음 — 그림 없이", i + 1)
    small = [i for i, s in enumerate(slides)
             if i not in big and s.get("type") not in ("quiz", "summary", "chat", "scene", "explain")]
    if small:
        brief = json.dumps([{k: slides[i].get(k) for k in ("type", "title", "subtitle", "eyebrow", "lead", "body", "items", "value",
                                                            "label", "choices", "left", "right", "steps", "draw")}
                            for i in small], ensure_ascii=False)
        try:
            data = parse_json(call_claude(ART_PROMPT.format(h_cover=640, h_body=420, palette=palette, slides=brief,
                                                            academic=ART_ACADEMIC if content.get("style") == "학술" else ""), run))
            for i, a in zip(small, data.get("art") or [], strict=False):
                art[i] = clean_svg(a) if isinstance(a, str) else None
        except Exception as e:  # noqa: BLE001
            log.warning("일러스트 생성 실패, 일러스트 없이 진행: %s", e)
    return art


def free_design(content: dict[str, Any], cfg: dict[str, Any], out_dir: Path) -> list[Path]:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    prompt = DESIGN_PROMPT.format(
        frontend=(SKILLS / "frontend-design" / "SKILL.md").read_text(encoding="utf-8"),
        canvas=(SKILLS / "canvas-design" / "SKILL.md").read_text(encoding="utf-8"),
        w=SIZE[0], h=SIZE[1], fontface=_fontface(), content=json.dumps(content, ensure_ascii=False, indent=1))
    run = {**cfg, "timeout_seconds": max(int(cfg.get("timeout_seconds", 300)), 900)}
    data = parse_json(call_claude(prompt, run))
    htmls = [h for h in data.get("slides", []) if isinstance(h, str) and "<" in h][:10]
    if not htmls:
        raise CaptionError("디자인 결과에 슬라이드 HTML이 없음")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "design-plan.txt").write_text(str(data.get("plan", "")), encoding="utf-8")
    paths = []
    with sync_playwright() as p, tempdir() as tmp:
        browser = launch(p)
        # 디자인 HTML은 모델이 쓴 것이므로 네트워크를 막고 렌더링만 한다
        ctx = browser.new_context(viewport={"width": SIZE[0], "height": SIZE[1]}, java_script_enabled=False)
        ctx.route("http*://**", lambda route: route.abort())
        page = ctx.new_page()
        for i, html in enumerate(htmls, 1):
            src = Path(tmp) / f"{i}.html"
            src.write_text(html, encoding="utf-8")
            page.goto(src.as_uri())
            page.wait_for_timeout(300)
            png = Path(tmp) / f"{i}.png"
            page.screenshot(path=str(png), clip={"x": 0, "y": 0, "width": SIZE[0], "height": SIZE[1]})
            out = out_dir / f"{i}.jpg"
            Image.open(png).convert("RGB").save(out, "JPEG", quality=93)
            paths.append(out)
        browser.close()
    return paths


def inner_photo_slots(slides: list[dict[str, Any]], limit: int = 2) -> list[int]:
    """안쪽 장 사진 자리: 표지·마지막 장 빼고, 연달아 두 장 안 되게, 최대 limit장."""
    out: list[int] = []
    for i, s in enumerate(slides[:10]):
        if 0 < i < len(slides) - 1 and (s.get("type") or "points") in ("points", "stat") and s.get("photo") \
                and (not out or i - out[-1] > 1) and len(out) < limit:
            out.append(i)
    return out


def make_topic(topic: str, cfg: dict[str, Any], out_dir: Path, design: str = "template",
               theme: dict[str, str] | None = None, kicker: str | None = None,
               topic_key: str | None = None) -> tuple[dict[str, Any], list[Path]]:
    """topic_key(tech·project 등)를 주면 원고의 'shots' 주소를 찍어 '실제 화면' 장으로 끼운다."""
    story, skeleton = story_for(topic_key, cfg)
    content = research(topic, cfg, n_max=10 if topic_key in STORY_TOPICS + ACADEMIC_TOPICS else 8, skeleton=skeleton, story=story)
    if topic_key in ACADEMIC_TOPICS:
        content["style"] = "학술"  # 카드 틀·그림이 학술 편으로 (요약의 '더 읽을거리', 도식 그림)
    (out_dir.parent / "content.json").write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    if design == "free":
        return content, free_design(content, cfg, out_dir)
    art = illustrate(content, cfg, theme)
    log.info("일러스트 %d/%d장", sum(1 for a in art if a), len(content["slides"]))
    (out_dir.parent / "art.json").write_text(json.dumps(art, ensure_ascii=False), encoding="utf-8")  # 다시 그릴 때 재사용
    from . import photos, themes
    colors = themes.get(topic_key)["photo"] if topic_key else None
    photo = photos.find(content.get("photo"), out_dir.parent, colors, topic=content.get("title") or topic, cfg=cfg)
    used = [photo] if photo else []
    if photo:
        log.info("표지 사진: %s (%s)", content["photo"], photo.credit)
    inner: dict[int, Any] = {}
    for i in inner_photo_slots(content["slides"]):
        s = content["slides"][i]
        ph = photos.find(s["photo"], out_dir.parent, colors, topic=s.get("title") or topic, cfg=cfg,
                         name=f"slide{i + 1}-photo", exclude={p.id for p in used})
        if ph:
            log.info("%d장 사진: %s (%s)", i + 1, s["photo"], ph.credit)
            inner[i] = ph
            used.append(ph)
    if used:
        content["caption"] = photos.add_credit(content["caption"], used)
        content["photo_credit"] = [{"credit": p.credit, "author": p.author, "page": p.page, "cover": p is photo}
                                  for p in used]
    media = render(template_slides(content, art, kicker, photo, inner), out_dir, theme=theme)
    if topic_key and content.get("shots") and cfg.get("shots", True):
        from . import shots
        try:
            media = shots.insert(content, media, out_dir, topic_key)
        except Exception:  # noqa: BLE001 — 화면을 못 찍어도 글 카드는 올린다
            log.exception("실제 화면 넣기 실패")
    return content, media


def media_kind(files: list[Path]) -> tuple[str, list[str]]:
    types = ["video" if f.suffix.lower() in (".mp4", ".mov") else "image" for f in files]
    if len(files) == 1:
        return ("REELS" if types[0] == "video" else "IMAGE"), types
    return "CAROUSEL", types


def stage_files(files: list[Path], out_dir: Path) -> list[Path]:
    """입력 파일을 작업 폴더로 복사한다. 이미지는 인스타 규격(JPEG)으로 바꾼다."""
    from PIL import Image

    out_dir.mkdir(parents=True, exist_ok=True)
    staged = []
    for i, f in enumerate(files, 1):
        if f.suffix.lower() in (".jpg", ".jpeg"):
            dst = out_dir / f"{i}.jpg"
            shutil.copy2(f, dst)
        elif f.suffix.lower() in (".png", ".webp"):
            dst = out_dir / f"{i}.jpg"
            Image.open(f).convert("RGB").save(dst, "JPEG", quality=93)
        else:
            dst = out_dir / f"{i}{f.suffix.lower()}"
            shutil.copy2(f, dst)
        staged.append(dst)
    return staged
