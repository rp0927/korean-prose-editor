#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_avoidance_pack.py — 문체 패턴 레지스트리에서 프롬프트용 회피 규칙을 생성한다.

사용:
  python3 generate_avoidance_pack.py
  python3 generate_avoidance_pack.py --write
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_lint_core as core  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REGISTRY = core.DEFAULT_REGISTRY
DEFAULT_OUT = os.path.join(HERE, "..", "references", "avoidance-pack.generated.md")
# 정적 파셜: 레지스트리(정규식 탐지 가능 패턴)로 표현할 수 없는 형태·통사 복원 규칙.
# SSOT는 references/fluent-korean-rules.md — 파셜은 그 주입용 축약본이다.
STATIC_PARTIALS = [
    os.path.join(HERE, "..", "references", "fluent-injection.partial.md"),
]


def gen(registry_path):
    data = core.load_raw(registry_path)
    patterns = data.get("patterns", [])
    hard = [t for t in patterns if t.get("severity", "").upper() == "HARD"]
    soft = [t for t in patterns if t.get("severity", "").upper() == "SOFT"]
    monitor = [t for t in patterns if t.get("severity", "").upper() == "MONITOR"]

    L = []
    L.append("<!-- 자동 생성: generate_avoidance_pack.py · SSOT=style-pattern-registry.json (v%s, %s). 직접 편집 금지. -->"
             % (data.get("version", "?"), data.get("updated", "?")))
    L.append("## 한국어 문체 회피 규칙")
    L.append("")
    for t in hard:
        reps = " / ".join(t.get("replacements", [])) or "맥락에 맞는 단어"
        # allow 가 무엇을 면제하는지는 패턴마다 다르다(문자 그대로의 용례 / 인용된 메타 참조 등).
        # 레지스트리가 allow_note 로 알려주면 그대로 쓰고, 없으면 중립 문구로 적는다.
        if t.get("allow_note"):
            scope = "%s를 제외하고 **사용 금지**" % t["allow_note"]
        elif t.get("allow"):
            scope = "레지스트리에 등록된 허용 예외를 제외하고 **사용 금지**"
        else:
            scope = "**사용 금지**"
        L.append("- **[HARD] %s** — %s. %s. 올바른 대체: %s."
                 % (t["id"], t.get("message", ""), scope, reps))
    for t in soft:
        reps = " / ".join(t.get("replacements", [])) or "맥락에 맞는 표현"
        L.append("- **[SOFT] %s** — %s. 대체: %s." % (t["id"], t.get("message", ""), reps))
    if monitor:
        ids = ", ".join(t["id"] for t in monitor)
        L.append("- **[MONITOR]** %s — 가급적 회피(현재 비차단, 추적 중)." % ids)
    L.append("")
    L.append("- 반복 효율보다 **정확성·명확성** 최우선. 한 단어가 여러 영어 개념을 덮는 번역 금지.")
    L.append("- 텍스트 안에 구현되지 않은 디자인 설명을 남기지 않는다. 실제 시각 산출물은 CSS나 디자인 시스템으로 구현한다.")
    L.append("- 상세 안내: `references/style-pattern-guide.md` · 레지스트리: `references/style-pattern-registry.json`")
    L.append("- 산출물 완료 전 `bash scripts/gate_korean_prose.sh <path>`를 실행한다.")
    for partial in STATIC_PARTIALS:
        if os.path.exists(partial):
            with open(partial, encoding="utf-8") as f:
                L.append("")
                L.append(f.read().rstrip("\n"))
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=DEFAULT_REGISTRY)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    text = gen(args.registry)
    if args.write:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print("[written] %s" % os.path.normpath(args.out))
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
