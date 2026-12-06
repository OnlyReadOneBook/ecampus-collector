#!/usr/bin/env python
"""ilos 과제 제출 — 첨부 1개 이상 + 짧은 본문.

제출 계약(3주차 과제 페이지에서 실측, 2026-09-12):
  첨부: POST /ilos/co/efile_upload_multiple2.acl  (plupload, path=K006, pf_st_flag=2)
        → FILE_SEQ 를 받아 화면의 [name=chk] 체크박스 id 로 꽂힌다
  제출: POST /ilos/st/course/report_insert.acl
        {ud, ky, RT_SEQ, JR_TXT, FILE_SEQS, EDITOR_SEQS, start, display, returnData:json}

업로드 응답 JSON 모양을 짐작해서 직접 POST 하지 않고, **실제 과제 페이지를 띄워
그 페이지의 JS(plupload · insertGo)를 그대로 태운다.** 사이트가 폼 필드를 바꿔도
같이 따라가고, FILE_SEQ 파싱을 내가 틀릴 여지가 없다.

제출 후에는 반드시 페이지를 다시 읽어 '제출일시' 와 첨부 파일명이 보이는지
확인한다 — 확인 못 하면 실패로 보고한다(조용히 성공했다고 하지 않는다).

    python submit_report.py --rt-seq 14428381 --file ~/school/.../week3_summary.docx \
        --text "3주차 요약서를 제출합니다." --user-approved   # 사용자가 제출을 지시했을 때만 [--dry-run]
"""
import argparse, html, re, sys, zipfile
from pathlib import Path


VIEW = "http://ecampus.konkuk.ac.kr/ilos/st/course/report_view_form.acl?RT_SEQ={seq}&SCH_KEY=&SCH_VALUE=&display=1&start=1"


def _login(page):
    import collect, config
    uid, pw = collect.keychain_creds()
    if not uid:
        sys.exit("키체인 미등록 — ./ec login 으로 등록하세요.")
    page.goto(config.LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(800)
    if collect.is_logged_in(page):
        return uid
    page.fill("#usr_id", uid)
    page.fill("#usr_pwd", pw)
    try:
        page.check("#s_campus")
    except Exception:
        pass
    page.evaluate("() => loginForm()")
    if not collect.wait_logged_in(page, 15000):
        sys.exit("로그인 실패 — ./ec login 으로 재등록하세요.")
    return uid


def _course_frame(page):
    """과제 본문이 있는 frame(=insertGo 가 정의된 곳)을 찾는다."""
    for fr in page.frames:
        try:
            if fr.evaluate("() => typeof insertGo === 'function'"):
                return fr
        except Exception:
            continue
    return page.main_frame


def docx_paragraphs(path: Path) -> list:
    """docx 본문 문단(표 칸 포함)을 순서대로. 병합 칸이 되풀이돼도 한 번만 낸다."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    out, seen = [], set()
    for chunk in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = html.unescape("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", chunk))).strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


REUSE_MIN = 40   # 이보다 짧은 줄(제출자 칸·학과·Keyword 머리)은 주차마다 같아도 된다


def check_body(files: list) -> int:
    """제출 전 본문 확인(1206). 본문을 찍고, 같은 폴더의 다른 docx 와 글자까지 같은 긴 문단이 있으면 멈춘다.

    1206 15주차 요약서가 14주차 파일을 양식으로 열어 채우면서 끝 문단 둘(그릴링·HPS)을 남긴 채
    제출됐다. 제출한 쪽은 본문을 읽지 않았다. 지난 주차 문단이 그대로 들어간 요약서는 내지 않는다.
    """
    bad = []
    for f in files:
        if f.suffix.lower() != ".docx":
            continue
        paras = docx_paragraphs(f)
        print(f"── 본문 확인: {f.name} ({sum(map(len, paras))}자, 문단 {len(paras)}개)")
        for t in paras:
            print("   " + t)
        mine = {t for t in paras if len(t) >= REUSE_MIN}
        for other in sorted(f.parent.glob("*.docx")):
            # 같은 주차의 초안(week11_summary_v1.docx 등)은 같은 글이 겹치는 게 정상이다
            if other.resolve() == f.resolve() or other.name.startswith("~$") or other.stem.startswith(f.stem):
                continue
            try:
                same = mine & set(docx_paragraphs(other))
            except (zipfile.BadZipFile, KeyError):
                continue
            for t in same:
                bad.append((f.name, other.name, t))
    if bad:
        print("✗ 다른 파일과 글자까지 같은 문단이 있습니다. 지난 주차 내용이 남은 채로 내지 않습니다:")
        for mine_name, other_name, t in bad:
            print(f"   {mine_name} ← {other_name}: {t[:120]}")
        return 4
    return 0


def parse_status(body: str) -> dict:
    """과제 화면 글에서 마감·지각 마감·제출 일시를 꺼낸다. 없으면 None."""
    def g(pat):
        m = re.search(pat, body)
        return m.group(1).strip() if m else None
    late = g(r"지각제출\s*(.+)")
    return {
        "마감": g(r"마감일\s*(\d{4}\.\d{2}\.\d{2}[^\n]*)"),
        "지각제출": late,
        "지각 마감": g(r"지각제출[^\n]*마감일\s*:\s*([^)\n]+)"),
        "제출일시": g(r"제출일시\s*([^\n]+)"),
    }


def status(rt_seq: str, course: str = "") -> int:
    """과제 하나의 마감·지각 마감·제출 일시·수정 가능 여부를 찍는다(1206).

    1206: 10주차 재제출을 두고 화면을 안 열고 「지각 제출로 잡힐 수 있다」고 짐작해 사용자에게
    결정을 넘겼다. 실제로는 지각 마감(11/13)이 지났고 수정 버튼도 없었다. 재제출·수정을 말하기 전에 이것을 본다.
    """
    from playwright.sync_api import sync_playwright
    import collect
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(user_data_dir=".auth-submit", headless=True)
        collect.force_korean(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        _login(page)
        if course and not collect.enter_course(page, course):
            ctx.close()
            sys.exit(f"과목 진입 실패: {course}")
        page.goto(VIEW.format(seq=rt_seq), wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        fr = _course_frame(page)
        body = fr.locator("body").inner_text(timeout=8000)
        can_edit = fr.locator("#uptBtn").count() > 0
        ctx.close()
    st = parse_status(body)
    for k, v in st.items():
        print(f"{k}: {v or '-'}")
    if st["제출일시"]:
        print("수정 가능: " + ("예(화면에 수정 버튼 있음)" if can_edit else "아니요(수정 버튼 없음 — 바꿀 수 없다)"))
    else:
        print("제출: 아직 안 함")
    return 0


def submit(rt_seq: str, files: list, text: str, dry_run: bool,
           course: str = "") -> int:
    for file_path in files:
        if not file_path.is_file():
            sys.exit(f"파일이 없습니다: {file_path}")
        # 교내 방화벽이 한글 파일명 업로드를 막는다 — 미리 걸러 조용한 실패를 막는다.
        if not re.fullmatch(r"[A-Za-z0-9._-]+", file_path.name):
            sys.exit(f"파일명에 영문·숫자 외 문자가 있습니다({file_path.name}). "
                     "교내 방화벽이 한글 파일명 업로드를 차단합니다.")
    if len({f.name for f in files}) != len(files):
        sys.exit("같은 이름의 파일이 둘 이상입니다 — 제출 확인을 파일명으로 하므로 이름을 다르게 하세요.")
    rc = check_body(files)
    if rc:
        return rc

    from playwright.sync_api import sync_playwright
    import collect

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=".auth-submit", headless=True, accept_downloads=False)
        collect.force_korean(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        alerts = []
        page.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
        _login(page)

        # 과목 강의실에 먼저 들어가야 report_view_form 이 열린다. 로그인만 하고 바로
        # 과제 URL 로 가면 ilos 가 main_form 으로 되돌려 보내고, 화면이 없으니 첨부
        # input 도 insertGo 도 없어 "input[type=file][multiple] 타임아웃" 으로 끝난다
        # (2026-09-16 3주차 제출에서 실측).
        if course and not collect.enter_course(page, course):
            ctx.close()
            sys.exit(f"과목 진입 실패: {course} — 과목명 키워드를 확인하세요.")

        page.goto(VIEW.format(seq=rt_seq), wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        if "report_view_form" not in (page.url or ""):
            ctx.close()
            sys.exit(f"과제 화면이 열리지 않았습니다(현재 {page.url}). "
                     "과목 진입이 풀렸는지 확인하세요.")
        fr = _course_frame(page)

        body = fr.locator("body").inner_text(timeout=8000)
        if "제출일시" in body:
            print("⚠ 이미 제출된 과제입니다. 덮어쓰지 않고 멈춥니다(수정은 화면에서).")
            ctx.close()
            return 2

        # 1) 첨부 — plupload 의 숨은 file input 에 직접 넣으면 페이지 JS 가 업로드한다
        finp = fr.locator("input[type=file][multiple]").first
        finp.set_input_files([str(f) for f in files])
        seqs = ""
        for _ in range(60 * len(files)):          # 업로드 완료 = 파일마다 [name=chk] 가 생김
            page.wait_for_timeout(500)
            seqs = fr.evaluate("() => typeof getFileSeqs === 'function' ? getFileSeqs() : ''")
            if seqs and len([x for x in re.split(r"[,|]", str(seqs)) if x.strip()]) >= len(files):
                break
        if not seqs or len([x for x in re.split(r"[,|]", str(seqs)) if x.strip()]) < len(files):
            print(f"✗ 첨부 업로드가 끝나지 않았습니다(FILE_SEQS={seqs!r}, 파일 {len(files)}개). 제출하지 않았습니다.")
            print("  alerts:", alerts)
            ctx.close()
            return 1
        print(f"✓ 첨부 업로드됨 — FILE_SEQS={seqs}")

        # 2) 본문 — insertGo 가 tinyMCE 에서 읽는다(비면 inputCheck 가 막는다)
        fr.evaluate("(t) => tinyMCE.get('JR_TXT').setContent('<p>' + t + '</p>')", text)

        if dry_run:
            print("--dry-run — 제출(insertGo)은 호출하지 않았습니다.")
            ctx.close()
            return 0

        # 3) 제출
        fr.evaluate("() => insertGo()")
        page.wait_for_timeout(4000)

        # 4) 검증 — 새로 읽어 '제출일시' 와 파일명이 보이는지 본다
        page.goto(VIEW.format(seq=rt_seq), wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        fr = _course_frame(page)
        body = fr.locator("body").inner_text(timeout=8000)
        ok_time = "제출일시" in body
        missing = [f.name for f in files if f.name not in body]
        ok_file = not missing
        ctx.close()

    if ok_time and ok_file:
        m = re.search(r"제출일시\s*(\S+\s*\S*\s*\S*)", body)
        print(f"✓ 제출 확인됨 — {m.group(1) if m else ''} · {', '.join(f.name for f in files)}")
        return 0
    print(f"✗ 제출 확인 실패 (제출일시={ok_time}, 안 보이는 첨부={missing}). 화면에서 직접 확인하세요.")
    print("  alerts:", alerts)
    return 1


def main():
    try:
        import config
    except Exception:
        config = None
    ap = argparse.ArgumentParser()
    ap.add_argument("--rt-seq", required=True, help="과제 RT_SEQ (과제 목록 링크에 있음)")
    ap.add_argument("--status", action="store_true",
                    help="제출하지 않고 마감·지각 마감·제출 일시·수정 가능 여부만 찍는다")
    ap.add_argument("--file", type=Path, nargs="+",
                    help="첨부 파일(여러 개면 공백으로 나열)")
    ap.add_argument("--text", default="요약서를 제출합니다.")
    ap.add_argument("--dry-run", action="store_true",
                    help="첨부 업로드까지만 하고 제출은 안 함")
    ap.add_argument("--course", default=getattr(config, "AUTO_COURSE", "") or "",
                    help="먼저 들어갈 과목명 키워드(기본: config.AUTO_COURSE)")
    ap.add_argument("--user-approved", action="store_true",
                    help="사용자가 대화에서 이 과제 제출을 명시적으로 지시했을 때만 붙인다. 루틴·자동 실행은 붙이지 않는다")
    a = ap.parse_args()
    if a.status:
        sys.exit(status(a.rt_seq, a.course))
    if not a.file:
        ap.error("--file 이 필요합니다(--status 가 아니면)")
    if not a.dry_run and not a.user_approved:
        sys.stderr.write("제출 거부: 과제 제출은 사용자가 그 주차 제출을 명시적으로 지시했을 때만 한다(1116). "
                         "지시가 있으면 --user-approved 를 붙여 다시 실행한다. 루틴·자동 실행은 저장까지만 한다.\n")
        sys.exit(3)
    sys.exit(submit(a.rt_seq, [f.expanduser() for f in a.file], a.text, a.dry_run, a.course))


if __name__ == "__main__":
    main()
