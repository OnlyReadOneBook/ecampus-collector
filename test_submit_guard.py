"""submit_report.py — 사용자 승인 표시(--user-approved) 없이는 제출하지 않는다(1116 사용자 지시)."""
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(*args):
    return subprocess.run([sys.executable, str(HERE / "submit_report.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")


class T(unittest.TestCase):
    def test_without_approval_refuses_before_login(self):
        r = run("--rt-seq", "1", "--file", "x.docx")
        self.assertEqual(r.returncode, 3)
        self.assertIn("--user-approved", r.stderr + r.stdout)

    def test_dry_run_also_needs_no_approval(self):
        # dry-run 은 제출하지 않으니 막지 않는다 — 파일이 없어 다른 이유로 끝나도 3 은 아니다
        r = run("--rt-seq", "1", "--file", "/nonexistent.docx", "--dry-run")
        self.assertNotEqual(r.returncode, 3)

    def test_multiple_files_are_each_checked_before_login(self):
        # 두 번째 파일이 없으면 로그인 전에 그 파일 이름으로 멈춘다
        ok = HERE / "submit_report.py"
        r = run("--rt-seq", "1", "--file", str(ok), "/nonexistent2.cpp", "--dry-run")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nonexistent2.cpp", r.stderr + r.stdout)

    def test_paragraph_reused_from_other_week_refuses_before_login(self):
        # 1206: 15주차 요약서가 14주차 파일을 양식으로 열어 채우다 끝 문단 둘을 남긴 채 제출됐다.
        d = Path(tempfile.mkdtemp())
        old = "이런 한계를 줄이는 방법으로 Matt Pocock의 grilling 스킬을 소개했다. 한 번에 하나만 묻는다."
        _docx(d / "week14_summary.docx", ["14주차 제목", old])
        _docx(d / "week15_summary.docx", ["15주차 표준화 강의는 성공한 표준과 실패한 표준의 사례를 다루었다.", old])
        r = run("--rt-seq", "1", "--file", str(d / "week15_summary.docx"), "--dry-run")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("week14_summary.docx", r.stdout + r.stderr)
        self.assertIn("grilling", r.stdout + r.stderr)

    def test_same_week_draft_is_not_reuse(self):
        d = Path(tempfile.mkdtemp())
        para = "11주차 강의는 엣지 추론의 분할과 오프로딩을 다루었고 모델 앙상블의 지연과 정확도를 비교했다."
        _docx(d / "week11_summary_v1.docx", [para])
        _docx(d / "week11_summary.docx", [para])
        r = run("--rt-seq", "1", "--file", str(d / "week11_summary.docx"), "--dry-run")
        self.assertNotEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_parse_status_reads_late_deadline(self):
        sys.path.insert(0, str(HERE))
        import submit_report as s
        body = ("제목\t10주차\n마감일\t2026.11.12 오후 11:59\n배점\t비공개\n"
                "지각제출\t허용 ( 마감일 : 2026.11.13 오후 11:59 )\n제출일시\t2026.10.31 오후 8:27:46\n")
        st = s.parse_status(body)
        self.assertEqual(st["마감"], "2026.11.12 오후 11:59")
        self.assertEqual(st["지각 마감"], "2026.11.13 오후 11:59")
        self.assertEqual(st["제출일시"], "2026.10.31 오후 8:27:46")

    def test_body_is_printed_before_login(self):
        # 제출하는 쪽이 본문을 읽고 내도록, 로그인 전에 본문을 찍는다
        d = Path(tempfile.mkdtemp())
        _docx(d / "week15_summary.docx", ["15주차 표준화 강의는 성공한 표준과 실패한 표준의 사례를 다루었다."])
        r = run("--rt-seq", "1", "--file", str(d / "week15_summary.docx"), "--dry-run")
        self.assertIn("성공한 표준과 실패한 표준", r.stdout)


def _docx(path, paras):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paras)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body>{body}</w:body></w:document>")


if __name__ == "__main__":
    unittest.main()
