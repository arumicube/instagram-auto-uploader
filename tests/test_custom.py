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
    assert "같은 형식(points)" in got and "points 장이 2장" in got and "quiz 다음이 answer가 아님" in got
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

    assert set(themes.ACTIVE) <= set(custom.SKELETONS)
    seen = []
    monkeypatch.setattr(custom, "call_claude", lambda p, cfg: seen.append(p) or json.dumps(_script()))
    custom.research("주제", {"command": ["claude"]}, attempts=1, skeleton=custom.SKELETONS["basics"])
    assert "이 게시물의 뼈대 (길치봇 동화 한 화" in seen[0] and seen[0].index("뼈대") < seen[0].index("# 출력")


def test_explainer_prompt_tells_a_gilchi_story():
    from uploader import custom

    assert "동화" in custom.CONTENT_PROMPT and "어느 날" in custom.EXPLAINER
    assert "지어내는 건 길치봇의 이야기뿐" in custom.CONTENT_PROMPT  # 사실은 바꾸지 않는다
    assert custom.SKELETONS["basics"] is custom.EXPLAINER
