"""Create original, synthetic classroom files. Does not edit permissions or overwrite files."""
from io import BytesIO
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def make_examples(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    files = {}

    sheet = Workbook()
    sheet.active.title = "小测"
    for row in [["姓名", "成绩"], ["小林", 86], ["小陈", 94]]:
        sheet.active.append(row)
    sheet.save(buf := BytesIO())
    files["scores.xlsx"] = buf.getvalue()

    doc = Document()
    doc.add_heading("学习任务", 0)
    doc.add_paragraph("先读讲义，再复习错题。周五完成随堂测验。")
    doc.save(buf := BytesIO())
    files["plan.docx"] = buf.getvalue()

    slides = Presentation()
    for title, body in [("词汇练习", "mean · 平均值"), ("动手算一算", "两个人的总分除以人数。")]:
        slide = slides.slides.add_slide(slides.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    slides.save(buf := BytesIO())
    files["lesson.pptx"] = buf.getvalue()

    pdf = PdfWriter()
    page = pdf.add_blank_page(width=480, height=320)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 24 Tf 32 244 Td (Class notes) Tj 0 -52 Td /F1 15 Tf "
                    b"(Mean = sum of scores / number of students.) Tj ET")
    page[NameObject("/Contents")] = stream
    pdf.write(buf := BytesIO())
    files["notes.pdf"] = buf.getvalue()
    files["readme.txt"] = "本目录仅含示例。请计算小测平均分，列出复习计划。\n".encode()

    for name, content in files.items():
        try:
            with (folder / name).open("xb") as f:
                f.write(content)
        except FileExistsError:
            print("保留已有文件", name)
    print(folder.resolve())


if __name__ == "__main__":
    make_examples(Path(__file__).resolve().parents[1] / "runtime" / "classroom")
