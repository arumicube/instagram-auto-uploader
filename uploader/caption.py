"""`claude -p`(Claude Code 헤드리스)로 인스타그램 캡션을 만든다."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from typing import Any

MAX_CAPTION = 2200          # 인스타그램 캡션 최대 길이
MAX_HASHTAGS = 5           # 인스타 해시태그 상한이 5개. 검색 키워드는 본문 문장에 넣는다
HASHTAG = re.compile(r"(?<![\w#])#\w+")


def count_hashtags(text: str) -> int:
    """'#태그' 개수. 'C#'이나 문장 속 '#' 하나는 세지 않는다."""
    return len(HASHTAG.findall(text))


def trim_hashtags(text: str, n: int = MAX_HASHTAGS) -> str:
    """해시태그가 n개를 넘으면 앞 n개만 남긴다 (넘친 태그 때문에 원고 전체를 버리지 않게)."""
    seen = 0

    def keep(m: re.Match[str]) -> str:
        nonlocal seen
        seen += 1
        return m.group(0) if seen <= n else ""

    out = HASHTAG.sub(keep, text)
    return re.sub(r"[ \t]{2,}", " ", out).rstrip() if seen > n else text

# 게시물에 레포·소스코드 이야기를 넣지 않는다 (게임만 소개).
BANNED = [
    re.compile(r"github\.com", re.I),
    re.compile(r"레포|리포지토리|저장소|오픈\s*소스|소스\s*코드|repo(sitory)?\b|open[- ]?source|pull request|커밋", re.I),
]


BRAND = "길치봇"
# 계정 공통 원고 규칙 — 카드 원고(custom)와 시리즈 기획(planner) 프롬프트에 함께 들어간다.
ACCOUNT_RULES = """# 계정 공통 규칙 (길치봇 @gilchi_bot — 다른 지침과 부딪치면 이 규칙이 우선)
- 독자: 로봇에 관심 있는 일반인. SLAM을 모르는 사람이 대부분이라고 보고 쓴다. 학생·엔지니어는 그다음.
- 눈높이: 중학생도 따라올 수 있는 문장. 전문 용어는 처음 나올 때 한 줄로 풀고 원어를 괄호에 붙인다. 예: 루프 클로저(loop closure). 수식은 쓰지 않는다.
  (예외: 'SLAM 개념' 학술 편은 원고 지침 3번대로 학부 고학년~대학원 입문 눈높이, 핵심 식 1~2개를 쓴다 — 사용자 요청 2026-12-31)
- 소식의 근거: 회사·연구소의 공식 발표, 보도자료, 원 논문이 있는 것만. 소문·유출·출처 없는 SNS 글은 다루지 않는다. "세계 최초" 같은 표현은 "회사 발표"라고 밝혀 쓴다.
- 시연 영상: 로봇이 스스로 움직였는지 사람이 원격 조종했는지는 회사가 밝힌 대로만. 밝히지 않았으면 "밝히지 않음"이라고 쓴다.
- SLAM 연결: 연결고리가 분명할 때만 잇고 억지로 엮지 않는다. 걷는 동작이나 시뮬레이션 소식에는 SLAM 설명을 붙이지 않는다.
- SLAM 범위: 설명의 중심은 LiDAR. 카메라는 LiDAR와 함께 쓰는 퓨전(LiDAR–카메라, LiDAR·IMU 결합)까지.
- 출처: 마지막 카드에 1차 출처 하나를 꼭 적는다. 소식은 공식 발표 페이지, 설명은 교재의 장이나 원 논문.
- 수치: 공식 자료나 논문에 있는 숫자만. 회사 수치는 "회사 발표", 논문 수치는 "저자 보고"로 표기한다.
- 그림: 다른 회사의 사진·영상·화면을 쓰지 않는다 (shots 는 항상 빈 배열). 실존 캐릭터 로봇의 모습을 그리지 않는다.
- 주가·종목·투자 판단·"관련주" 이야기는 하지 않는다. (투자 유치 사실은 공식 발표가 있으면 가능)
- 금지: 출처 없는 성능 비교, "혁명"·"완전히 해결"·"끝판왕" 같은 과장.
- 해시태그 딱 5개: #길치봇 1개 + 주제 태그 3개 + 대상 태그 1개. 예: #길치봇 #로봇 #휴머노이드 #SLAM #테크뉴스"""
SCRIPT_BANNED = [
    re.compile(r"(?<!산업)(?<!산업 )혁명"),
    re.compile(r"완전히\s*해결|끝판왕"),
    re.compile(r"관련주|추천\s*종목|종목\s*추천|목표\s*주가|(?<![가-힣])주가[는가도를]?\s*(?:상승|하락|급등|급락|오르|올랐|내렸|전망)"),
]


def check_script(content: dict[str, Any]) -> list[str]:
    """카드 원고와 캡션이 계정 규칙을 어겼는지. 빈 목록이면 통과."""
    caption = str(content.get("caption") or "")
    text = json.dumps(content.get("slides") or [], ensure_ascii=False) + "\n" + caption
    problems = [f"금지 표현: {m.group(0)}" for pat in SCRIPT_BANNED if (m := pat.search(text))]
    tags = HASHTAG.findall(caption)
    if f"#{BRAND}" not in tags:
        problems.append(f"캡션에 #{BRAND} 해시태그 없음")
    if len(tags) != MAX_HASHTAGS:
        problems.append(f"해시태그가 {MAX_HASHTAGS}개가 아님 ({len(tags)}개)")
    if not content.get("sources"):
        problems.append("sources(출처)가 비어 있음")
    return problems


STYLE_LIMIT = 70  # 카드 한 칸의 글자 수 상한 (출처 제외)


def style_problems(content: dict[str, Any]) -> list[str]:
    """카드 형식 권장(같은 형식 연달아, 긴 문장 등). 어겨도 올릴 수는 있다 — 한 번 고쳐 보게 하는 용도."""
    slides = [s for s in content.get("slides") or [] if isinstance(s, dict)]
    types = [s.get("type") for s in slides]
    out = []
    for i in range(1, len(types)):
        if types[i] == types[i - 1] and not (types[i] == "scene" and types[max(0, i - 3):i].count("scene") < 3):  # 웹툰 컷은 세 장까지 연달아
            out.append(f"{i}·{i + 1}장이 같은 형식({types[i]})")
    if types.count("points") > 1:
        out.append(f"points 장이 {types.count('points')}장 (1장까지)")
    for i, t in enumerate(types):
        reveal = i + 1 < len(types) and (types[i + 1] == "answer" or types[i + 1] == "scene" and slides[i + 1].get("fact"))
        if t == "quiz" and not reveal:  # 이야기 편은 정답을 터뜨리는 웹툰 컷(fact 있음)도 된다
            out.append(f"{i + 1}장 quiz 다음이 answer(또는 정답 컷)가 아님")
    if types and types[-1] != "summary":
        out.append("마지막 장이 summary가 아님")

    def texts(x: Any):
        if isinstance(x, str):
            yield x
        elif isinstance(x, dict):
            for k, v in x.items():
                if k not in ("source", "photo", "type", "draw", "look", "tone", "from", "time"):  # 그림 연출·설정은 카드에 안 찍힘
                    yield from texts(v)
        elif isinstance(x, list):
            for v in x:
                yield from texts(v)

    long = [t for s in slides for t in texts(s) if len(t.replace("[[", "").replace("]]", "")) > STYLE_LIMIT]
    if long:
        out.append(f"카드 글이 {STYLE_LIMIT}자를 넘음: '{long[0][:30]}…' 등 {len(long)}곳")
    return out


class CaptionError(RuntimeError):
    pass


def link_of(src: dict[str, Any]) -> str:
    """게시물에 꼭 들어가야 하는 링크 (게임: 플레이 링크, 레포 소개: 레포 주소)."""
    return src["repo_url"] if src.get("mode") == "repo" else src["play_url"]


def build_prompt(src: dict[str, Any], kind: str, scene: str, slides: list[str], recent: list[str]) -> str:
    facts = "\n".join(f"- {f}" for f in src["facts"])
    slide_txt = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(slides)) or "(없음)"
    recent_txt = "\n---\n".join(c[:400] for c in recent) or "(없음)"
    kind_ko = {"REELS": "릴스(짧은 데모 영상)", "CAROUSEL": "캐러셀(카드뉴스 여러 장)", "STORIES": "스토리"}.get(kind, kind)
    if src.get("mode") == "repo":
        who = "오픈소스 개발 도구를 만드는 개발자"
        subject = "프로젝트"
        rules = f"""- 첫 줄은 개발자가 공감할 짧은 훅이면서, 검색할 만한 키워드(예: Claude Code, AI 코딩 에이전트)를 자연스럽게 담는다. 과장 광고 말투는 피한다.
- 본문 4~7줄. 무엇을 해 주는지, 어떻게 쓰는지(설치 흐름), 개인정보·셀프 호스팅 같은 특징 중 2~3개를 구체적으로. 위 사실에 없는 기능·수치를 지어내지 않는다.
- 레포 링크 줄을 꼭 넣는다: "▶ GitHub: {src['repo_url']}" (프로필 링크에도 있다고 덧붙인다).
- 아직 베타라는 점을 솔직하게 한 줄 넣는다.
- 마지막 줄에 해시태그 딱 5개(검색 키워드는 본문 문장에)만: #{src['hashtag']} 1개 + 주제 태그 3개 + 대상 태그 1개(예: #개발자). 너무 큰 태그(#AI, #개발) 대신 구체적인 중간 크기 태그."""
    else:
        who = "인디 게임 개발자"
        subject = "게임"
        rules = f"""- 첫 줄은 스크롤을 멈추게 하는 짧은 훅이면서, 사람들이 검색할 말(예: 대학원생 게임, 웹게임 추천)을 자연스럽게 담는다. 대학원생·연구실 공감 유머 톤, 과장 광고 말투는 피한다.
- 본문 3~6줄. 이번 장면과 게임 특징 1~2개만 골라 구체적으로. 위 사실에 없는 기능을 지어내지 않는다.
- 플레이 링크 줄을 꼭 넣는다: "▶ 플레이: {src['play_url']}" (폰 가로·세로 모두, 설치 없이 브라우저에서).
- GitHub 저장소, 레포, 소스코드, 오픈소스, 개발 과정 이야기는 절대 쓰지 않는다. 게임만 소개한다.
- 마지막 줄에 해시태그 딱 5개(검색 키워드는 본문 문장에)만 (한국어 위주): #{src.get('hashtag', '길치봇')} 1개 + 주제 태그 3개(#웹게임추천 #디펜스게임 등) + 대상 태그 1개(#대학원생공감 등). 너무 큰 태그는 쓰지 않는다."""
    return f"""너는 {who}의 인스타그램 계정 캡션을 쓰는 사람이다. 아래 {subject}를 소개하는 {kind_ko} 게시물 캡션을 한국어로 써라.

# {subject}
이름: {src['title']}
한 줄 소개: {src['tagline']}
링크: {link_of(src)}
{facts}

# 이번 게시물
장면: {scene}
슬라이드/화면 구성:
{slide_txt}

# 최근에 쓴 캡션 (표현·첫 문장이 겹치지 않게)
{recent_txt}

# 규칙
{rules}
- 이모지는 3개 이하.
- 전체 1200자 이내.

출력은 JSON 객체 하나만, 다른 말 없이: {{"caption": "..."}}"""


def validate(caption: str, link: str, allow_repo: bool = False) -> list[str]:
    problems = []
    if not caption.strip():
        problems.append("빈 캡션")
    if len(caption) > MAX_CAPTION:
        problems.append(f"{MAX_CAPTION}자 초과")
    if count_hashtags(caption) > MAX_HASHTAGS:
        problems.append(f"해시태그 {MAX_HASHTAGS}개 초과")
    if link.rstrip("/") not in caption:
        problems.append("필수 링크 없음")
    for pat in [] if allow_repo else BANNED:
        m = pat.search(caption)
        if m:
            problems.append(f"금지 표현: {m.group(0)}")
    return problems


def parse_json(output: str) -> dict[str, Any]:
    """모델 출력에서 가장 바깥 JSON 객체를 꺼낸다 (앞뒤 설명·코드펜스 무시)."""
    m = re.search(r"\{.*\}", output, re.S)
    if not m:
        raise CaptionError(f"JSON을 찾지 못함: {output[:300]}")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise CaptionError(f"JSON 파싱 실패: {e}: {output[:300]}") from e
    if not isinstance(data, dict):
        raise CaptionError(f"JSON 객체가 아님: {output[:300]}")
    return data


def parse(output: str) -> str:
    data = parse_json(output)
    if not isinstance(data.get("caption"), str):
        raise CaptionError(f"caption 키 없음: {output[:300]}")
    return data["caption"].strip()


def call_claude(prompt: str, cfg: dict[str, Any]) -> str:
    cmd = list(cfg["command"])
    if cfg.get("model"):
        cmd += ["--model", cfg["model"]]
    # 프로젝트 폴더의 CLAUDE.md·메모리를 끌어오지 않도록 빈 임시 폴더에서 실행한다.
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd,
                              timeout=cfg.get("timeout_seconds", 300))
    if proc.returncode != 0:
        raise CaptionError(f"claude 실행 실패({proc.returncode}): {(proc.stderr or proc.stdout)[-1000:]}")
    return proc.stdout


def generate(src: dict[str, Any], cfg: dict[str, Any], kind: str, scene: str, slides: list[str],
             recent: list[str], attempts: int = 3) -> str:
    prompt = build_prompt(src, kind, scene, slides, recent)
    last: list[str] = []
    for _ in range(attempts):
        caption = parse(call_claude(prompt, cfg))
        last = validate(caption, link_of(src), allow_repo=src.get("mode") == "repo")
        if not last:
            return caption
        prompt += "\n\n# 직전 결과의 문제 (고쳐서 다시)\n- " + "\n- ".join(last)
    raise CaptionError("캡션 검증 실패: " + ", ".join(last))


# 영어 요약 — 해외 검색·추천용. 해시태그 줄 바로 위에 짧게 (한국어 본문 번역 아님).
EN_RULE = ("해시태그 줄 바로 위에 '🌏 '로 시작하는 영어 요약 1~2문장(200자 이내, 핵심과 도구 이름 위주)을 한 줄 넣는다. "
           "단 공감·유머·말장난 원고, 한국 증시 내용이면 넣지 않는다.")
