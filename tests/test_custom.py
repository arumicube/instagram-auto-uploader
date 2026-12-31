from pathlib import Path

from uploader.caption import build_prompt, link_of, validate
from uploader.custom import clean_svg, media_kind, template_slides

REPO = {"mode": "repo", "title": "Agent Office", "hashtag": "AgentOffice", "tagline": "픽셀 사무실",
        "repo_url": "https://github.com/apg0001/Agent-Office", "facts": ["셀프 호스팅"]}


def test_repo_mode_allows_repo_and_requires_link():
    assert link_of(REPO) == REPO["repo_url"]
    cap = f"오픈소스로 공개했어요\n▶ GitHub: {REPO['repo_url']}"
    assert validate(cap, link_of(REPO), allow_repo=True) == []
    assert "필수 링크 없음" in validate("오픈소스", link_of(REPO), allow_repo=True)
    prompt = build_prompt(REPO, "CAROUSEL", "레포 소개", ["표지"], [])
    assert "GitHub" in prompt and "베타" in prompt


def test_media_kind():
    assert media_kind([Path("a.jpg")]) == ("IMAGE", ["image"])
    assert media_kind([Path("a.mp4")]) == ("REELS", ["video"])
    assert media_kind([Path("a.jpg"), Path("b.png")])[0] == "CAROUSEL"


def test_template_slides_maps_types():
    content = {"slides": [{"type": "cover", "title": "T", "subtitle": "S"},
                          {"type": "points", "title": "P", "items": [{"head": "h", "body": "b"}]},
                          {"type": "stat", "title": "N", "value": "42%", "label": "점유율", "body": "설명"}],
               "sources": ["연합뉴스"]}
    slides = template_slides(content, ["<svg/>", None], kicker="주간 논문 픽")
    assert [n for n, _ in slides] == ["story", "story", "story"]
    assert [c["kind"] for _, c in slides] == ["cover", "points", "stat"]
    assert slides[0][1]["subtitle"] == "S" and slides[0][1]["kicker"] == "주간 논문 픽"
    assert slides[0][1]["art"] == "<svg/>" and slides[1][1]["art"] is None and slides[2][1]["art"] is None
    assert slides[2][1]["value"] == "42%"
    assert slides[0][1]["footnote"] == "출처는 캡션에"  # 잘린 첫 출처가 모든 장에 찍히지 않게


def test_clean_svg_keeps_shapes_and_drops_unsafe_parts():
    raw = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 420" width="900" onload="alert(1)">'
           '<script>alert(1)</script><defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>'
           '<rect x="1" y="2" width="3" height="4" fill="url(#g)"/><circle cx="1" cy="1" r="2" fill="url(http://x)"/>'
           '<image href="http://x/a.png"/><text>hi</text><path d="M0 0L1 1" stroke="#000"/></svg>')
    out = clean_svg(raw)
    assert out.startswith("<svg") and 'viewBox="0 0 900 420"' in out and "linearGradient" in out
    assert "script" not in out and "onload" not in out and "http://x" not in out
    assert "<image" not in out and "<text" not in out and 'fill="url(#g)"' in out and "<path" in out
    assert clean_svg("<div>not svg</div>") is None and clean_svg("<svg><broken") is None


def test_cover_numbered_subtitle_becomes_lines():
    from uploader.custom import split_teaser

    assert split_teaser("이번 주 ① 코딩 에이전트 ② 블렌더 영상 ③ 속도 읽는 모델") == (
        "이번 주", ["코딩 에이전트", "블렌더 영상", "속도 읽는 모델"])
    assert split_teaser("그냥 부제") == ("그냥 부제", [])
    s = template_slides({"slides": [{"type": "cover", "title": "T", "subtitle": "", "points": ["a", "b"]}]})
    assert s[0][1]["teaser"] == ["a", "b"]


def _script(**kw):
    return {"slides": [{"type": "cover", "title": "로봇도 길을 잃는다"}], "sources": ["Probabilistic Robotics 7장"],
            "caption": "본문\n#길치봇 #로봇 #SLAM #로봇청소기 #테크뉴스", **kw}


def test_check_script_enforces_account_rules():
    from uploader.caption import check_script

    assert check_script(_script()) == []
    assert any("혁명" in p for p in check_script(_script(slides=[{"title": "로봇 혁명이 왔다"}])))
    assert check_script(_script(slides=[{"title": "4차 산업혁명 이후"}])) == []   # 역사 용어는 통과
    assert any("관련주" in p for p in check_script(_script(caption="관련주 정리 #길치봇 #a #b #c #d")))
    assert any("#길치봇" in p for p in check_script(_script(caption="#a #b #c #d #e")))
    assert any("5개가 아님" in p for p in check_script(_script(caption="#길치봇 #로봇")))
    assert any("출처" in p for p in check_script(_script(sources=[])))


def test_research_rewrites_when_rules_broken(monkeypatch):
    import json

    from uploader import custom

    prompts, outs = [], [_script(caption="해시태그 없음"), _script()]
    monkeypatch.setattr(custom, "call_claude", lambda p, cfg: prompts.append(p) or json.dumps(outs[len(prompts) - 1]))
    assert custom.research("주제", {"command": ["claude"]})["caption"].endswith("#테크뉴스")
    assert len(prompts) == 2 and "길치봇 @gilchi_bot" in prompts[0] and "해시태그가 5개가 아님" in prompts[1]
    assert "직전 원고" in prompts[1]  # 처음부터 다시 조사하지 않고 직전 원고를 고치게


def test_style_problems_want_variety_and_short_text():
    from uploader.caption import style_problems

    good = {"slides": [{"type": "cover", "title": "T"}, {"type": "quiz", "title": "Q", "choices": ["a", "b"]},
                       {"type": "answer", "value": "a"}, {"type": "summary", "items": ["x"], "source": "s" * 200}]}
    assert style_problems(good) == []
    bad = {"slides": [{"type": "cover"}, {"type": "points"}, {"type": "points"}, {"type": "quiz"},
                      {"type": "statement", "title": "[[" + "가" * 71 + "]]"}]}
    got = " | ".join(style_problems(bad))
    assert "같은 형식(points)" in got and "points 장이 2장" in got and "quiz 다음이 answer(또는 정답 컷)가 아님" in got
    assert "마지막 장이 summary가 아님" in got and "70자를 넘음" in got


def test_template_slides_new_kinds():
    content = {"slides": [
        {"type": "quiz", "title": "Q", "choices": ["a", "b", "c", "d"]},
        {"type": "answer", "value": "B", "body": "이유"},
        {"type": "statement", "eyebrow": "핵심", "title": "한 문장"},
        {"type": "vs", "title": "V", "left": {"head": "L"}, "right": {"head": "R"}},
        {"type": "steps", "title": "S", "steps": [{"head": "1"}, "잘못된 값", {"head": "2"}]},
        {"type": "summary", "title": "요약", "items": ["x"], "try": "해 보기", "next": "다음", "source": "책"}]}
    s = [c for _, c in template_slides(content, ["<svg/>"] * 6)]
    assert [c["kind"] for c in s] == ["quiz", "answer", "statement", "vs", "steps", "summary"]
    assert s[0]["choices"] == ["a", "b", "c"] and s[0]["art"] is None  # 퀴즈는 마스코트
    assert s[1]["value"] == "B" and s[2]["eyebrow"] == "핵심" and s[3]["left"] == {"head": "L"}
    assert s[4]["steps"] == [{"head": "1"}, {"head": "2"}]
    assert s[5]["try_it"] == "해 보기" and s[5]["source"] == "책" and s[5]["art"] is None


def test_highlight_filter_escapes():
    from uploader.cards.render import hl

    assert str(hl("사진은 [[한 줄씩]] <b>")) == '사진은 <span class="hl">한 줄씩</span> &lt;b&gt;'
    assert str(hl(None)) == ""


def test_cards_show_brand():
    assert template_slides({"slides": [{"type": "cover", "title": "T"}]})[0][1]["brand"] == "길치봇"


def test_each_topic_has_a_skeleton_in_the_prompt(monkeypatch):
    import json

    from uploader import custom, themes

    for key in themes.ACTIVE:
        story, skeleton = custom.story_for(key, {})
        assert story.startswith(("3. 재미", "3. 문체")) and skeleton.startswith("# 이 게시물의 뼈대")
    seen = []
    monkeypatch.setattr(custom, "call_claude", lambda p, cfg: seen.append(p) or json.dumps(_script()))
    story, skeleton = custom.story_for("basics", {})
    custom.research("주제", {"command": ["claude"]}, attempts=1, skeleton=skeleton, story=story)
    assert "막장 드라마를 인스타툰으로 한 화" in seen[0] and seen[0].index("뼈대") < seen[0].index("# 출력")
    assert "{story}" not in seen[0] and "3. 재미 — 막장 드라마처럼" in seen[0]
    # 이야기 편은 끝까지 웹툰: 원리도 컷 속 대사 + fact 한 줄로, 강의 화면은 뼈대에 없다
    body = [ln for ln in custom.EXPLAINER_DRAMA.splitlines() if ln[:2].rstrip(".").isdigit()]
    assert not any(t in ln.split("—")[0] for ln in body for t in ("answer", "steps", "vs", "stat", "statement", "points"))
    assert sum("scene + fact" in ln for ln in body) >= 2 and "fact(진짜 과학 한 줄" in seen[0]
    # 이야기만으로는 개념이 뭔지 가늠이 안 된다 → 교과서 한 장은 꼭 (두 말투 모두)
    for sk in (custom.EXPLAINER_DRAMA, custom.EXPLAINER_FAIRY):
        assert sum(ln.split("—")[0].strip().endswith("explain") for ln in sk.splitlines() if ln[:2].rstrip(".").isdigit()) == 1
    assert "explain: 교과서 한 장" in seen[0]


def test_story_style_follows_config_and_news_stays_factual():
    from uploader import custom

    assert custom.story_for("slam", {"story": "동화"}) == (custom.ACADEMIC, custom.SLAM_ACADEMIC)  # 금요일 SLAM 편은 말투 설정과 상관없이 학술로
    assert custom.story_for("basics", {"story": "동화"}) == (custom.FAIRY, custom.EXPLAINER_FAIRY)
    assert custom.story_for("basics", {"story": "드라마"}) == (custom.DRAMA, custom.EXPLAINER_DRAMA)
    assert custom.story_for("basics", {"story": "없는말투"})[0] is custom.DRAMA  # 모르는 값은 기본(드라마)
    assert custom.story_for("news", {"story": "드라마"}) == (custom.PLAIN, custom.NEWS)  # 실존 회사가 나오는 소식은 이야기로 꾸미지 않는다
    for text in (custom.FAIRY, custom.DRAMA):
        assert "과학 사실·숫자·출처는 실제 그대로" in text and "실존 인물·회사·제품" in text


def test_slam_is_written_academically_with_an_equation_card(monkeypatch):
    from uploader import custom
    from uploader.cards.render import math

    # 뼈대: 이야기 카드 없이 문제 정의 → 구조 그림 → 핵심 식 → 알고리즘 → 비교 → 결과 → 한계 → 요약
    body = [ln.split("—")[0].strip() for ln in custom.SLAM_ACADEMIC.splitlines() if ln[:2].rstrip(".").isdigit()]
    assert not any(t in ln for ln in body for t in ("scene", "chat", "quiz"))
    assert sum(ln.endswith("equation") for ln in body) == 1 and sum(ln.endswith("explain") for ln in body) == 1
    assert "학술" in custom.ACADEMIC and "원 논문" in custom.ACADEMIC and "이야기·의인화" in custom.ACADEMIC
    assert "slam" not in custom.STORY_TOPICS

    content = {"style": "학술", "slides": [
        {"type": "equation", "title": "베이즈 필터", "formula": "bel(x_{t}) = η p(z_{t} | x_{t}) bel‾(x_{t})", "body": "측정으로 갱신",
         "terms": [{"sym": "η", "body": "정규화 상수"}, {"body": "기호 없음"}], "ref": "Probabilistic Robotics 2장"},
        {"type": "summary", "title": "요약", "items": ["a"], "try": "더 읽을거리: Probabilistic Robotics 2.4절"}]}
    (_, eq), (_, sm) = custom.template_slides(content)
    assert eq["kind"] == "equation" and eq["formula"] == ["bel(x_{t}) = η p(z_{t} | x_{t}) bel‾(x_{t})"]
    assert [t["sym"] for t in eq["terms"]] == ["η"] and eq["ref"] == "Probabilistic Robotics 2장"
    assert sm["try_label"] == "더 읽을거리" and sm["try_it"] == "Probabilistic Robotics 2.4절"  # 머리말이 두 번 찍히지 않게
    assert custom.template_slides({"slides": [content["slides"][1]]})[0][1]["try_label"] is None  # 다른 편은 '직접 해 보기'

    # 식 표기: 첨자는 sub/sup, 변수는 기울임, 낱말(argmin·bel)은 바로 선 글자, 나머지는 이스케이프
    html = str(math("x^{*} = argmin_{x} Σ e_{ij}^{T} Ω e_{ij} <b>"))
    assert str(math(r"\bar{bel}(x_{t-1}) \hat{x}")) == ('<span class="ov"><span class="mu">bel</span></span>(<i>x</i><sub><i>t</i>−1</sub>) '
                                                     '<i>x\u0302</i>')
    assert "<sup>*</sup>" in html and '<span class="mu">argmin</span><sub><i>x</i></sub>' in html
    assert '<span class="mu">Σ</span>' in html and '<span class="ss"><sup><i>T</i></sup><sub><i>i</i><i>j</i></sub></span>' in html and "&lt;" in html and "<b>" not in html

    # 작은 그림도 마스코트·장면 대신 도식으로
    prompts = []
    monkeypatch.setattr(custom, "call_claude", lambda prompt, cfg: prompts.append(prompt) or '{"art": []}')
    custom.illustrate({"style": "학술", "slides": [{"type": "statement", "title": "문제 정의"}]}, {"command": ["claude"]}, None)
    custom.illustrate({"slides": [{"type": "statement", "title": "문제 정의"}]}, {"command": ["claude"]}, None)
    assert "학술 편" in prompts[0] and "학술 편" not in prompts[1]


def test_scene_and_chat_slides():
    from uploader import custom

    content = {"sources": ["x"], "slides": [
        {"type": "scene", "narration": "그날 밤", "sfx": "쾅!", "draw": "비 오는 골목", "fact": "라이다는 빛을 직접 쏜다",
         "lines": [{"who": "길치봇", "text": "안 보여"}, {"who": "라이다", "text": "내가 잴게", "tone": "shout"}, {"text": "셋째는 버림"}]},
        {"type": "chat", "title": "카메라 오빠", "messages": [{"from": "me", "text": "어디야?", "unread": True}, {"from": "them"}]},
        {"type": "quiz", "title": "왜?", "choices": ["a", "b"]},
        {"type": "scene", "lines": [{"who": "라이다", "text": "빛이 없어서야"}], "fact": "정답: 카메라는 주변 빛이 있어야 찍힌다"},
    ]}
    (_, scene), (_, chat), _, (_, reveal) = custom.template_slides(content, ["<svg/>", "<svg/>", None, None])
    assert scene["kind"] == "scene" and scene["art"] == "<svg/>" and len(scene["lines"]) == 2 and scene["sfx"] == "쾅!"
    assert scene["fact"] == "라이다는 빛을 직접 쏜다" and scene["fact_label"] == "진짜 과학"
    assert reveal["fact_label"] == "정답"  # 퀴즈 바로 뒤 컷은 정답 폭로
    assert reveal["fact"] == "카메라는 주변 빛이 있어야 찍힌다"  # 머리말이 두 번 찍히지 않게
    assert chat["kind"] == "chat" and chat["art"] is None and chat["messages"] == [{"from": "me", "text": "어디야?", "unread": True}]


def test_style_allows_three_webtoon_panels_in_a_row_and_ignores_drawing_notes():
    from uploader.caption import style_problems

    def script(types, draw="짧음", fact=None):
        return {"slides": [{"type": t, "title": "t", "draw": draw, "fact": fact} for t in types] + [{"type": "summary", "title": "s"}]}

    assert not style_problems(script(["cover", "scene", "scene", "scene", "chat", "scene", "scene"]))
    assert any("같은 형식(scene)" in p for p in style_problems(script(["cover", "scene", "scene", "scene", "scene"])))
    assert not style_problems(script(["cover", "scene"], draw="아주 긴 그림 연출 " * 20))  # 연출 메모는 카드에 안 찍힌다
    # 이야기 편: 퀴즈 다음에 정답을 터뜨리는 컷(fact 있음)이 와도 된다. fact 없는 컷은 안 됨
    assert not style_problems(script(["cover", "quiz", "scene"], fact="정답 한 줄"))
    assert any("quiz 다음이" in p for p in style_problems(script(["cover", "quiz", "scene"])))


def test_explain_card_has_a_labeled_diagram_and_numbered_parts(monkeypatch):
    from uploader import custom

    content = {"slides": [{"type": "explain", "title": "라이다는 [[빛 줄자]]", "body": "정의", "where": "로봇청소기 위",
                           "draw": "회전 센서와 벽", "parts": [{"head": "쏜다", "body": "레이저"}, {"head": "잰다"}, {"body": "이름 없음"},
                                                           {"head": "넷"}, {"head": "다섯"}]}]}
    (_, card), = custom.template_slides(content, ["<svg/>"])
    assert card["kind"] == "explain" and card["where"] == "로봇청소기 위" and card["art"] == "<svg/>"
    assert [x["head"] for x in card["parts"]] == ["쏜다", "잰다", "넷"]  # 이름 없는 건 빼고 세 칸까지

    # 설명 그림만 글자(번호·짧은 이름)를 남기고, 글자는 이스케이프한다. 다른 그림은 글자를 지운다
    svg = '<svg viewBox="0 0 10 10"><text x="1" font-size="30" onclick="x()">벽 &amp; <tspan fill="#fff">반사</tspan> &lt;b&gt;</text></svg>'
    kept = custom.clean_svg(svg, allow_text=True)
    assert "벽 &amp; " in kept and ">반사</tspan>" in kept and "&lt;b&gt;" in kept and "onclick" not in kept and 'font-size="30"' in kept
    assert "<text" not in custom.clean_svg(svg)

    prompts = []

    def fake(prompt, cfg):
        prompts.append(prompt)
        return '<svg viewBox="0 0 960 640"><text x="5" fill="#fff">센서</text></svg>'

    monkeypatch.setattr(custom, "call_claude", fake)
    art = custom.illustrate({"slides": [{"type": "cover", "title": "표"}, content["slides"][0]]}, {"command": ["claude"]}, None)
    assert art[1] and "센서" in art[1]                                    # 설명 그림은 글자를 살린다
    assert "과학 교과서 삽화가" in prompts[0] and "1. 쏜다: 레이저" in prompts[0] and "로봇청소기 위" in prompts[0]
    assert all("과학 교과서" not in p for p in prompts[1:])                 # 표지 등 나머지는 원래 그림 지시


def test_story_illustrations_are_drawn_one_panel_at_a_time_without_time_limit(monkeypatch):
    import json

    from uploader import custom

    calls = []

    def fake(prompt, cfg):
        calls.append((prompt, cfg["timeout_seconds"]))
        if "인스타툰" in prompt:
            return '설명 <svg viewBox="0 0 960 960"><rect width="10" height="10"/></svg> 끝'
        return json.dumps({"art": ['<svg viewBox="0 0 900 420"><circle r="3"/></svg>']})

    monkeypatch.setattr(custom, "call_claude", fake)
    content = {"cast": [{"name": "라이다", "look": "원통 몸, 날카로운 눈"}], "slides": [
        {"type": "cover", "title": "표지", "draw": "맞서는 둘"}, {"type": "chat", "title": "오빠", "messages": []},
        {"type": "scene", "narration": "밤", "draw": "골목"}, {"type": "answer", "value": "답"}, {"type": "summary", "title": "s"}]}
    art = custom.illustrate(content, {"command": ["claude"], "timeout_seconds": 300}, None)
    assert [a is not None for a in art] == [True, False, True, True, False]
    assert all(t is None for _, t in calls)                       # 시간 제한 없음
    assert sum("인스타툰" in p for p, _ in calls) == 2              # 표지·컷은 한 장씩
    assert "라이다: 원통 몸" in calls[0][0] and "막장" in calls[0][0]  # 인물 설정·분위기가 그림 지시에
