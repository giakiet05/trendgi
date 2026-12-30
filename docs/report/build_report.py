"""Build the UIT graduation thesis DOCX report following Appendix 2 formatting rules.

Renders the outer cover, inner cover, defense committee information,
acknowledgements, Table of Contents, placeholder front-matter lists,
Abstract (starting Arabic page numbering at 1), and all completed chapter
Markdown files in `docs/report/chapters/`.
"""

from __future__ import annotations

from pathlib import Path
import re
import struct
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


REPORT_DIR = Path("/home/giakiet05/programming/thesis/docs/report")
CHAPTERS_DIR = REPORT_DIR / "chapters"
OUTPUT_PATH = REPORT_DIR / "23520819_SE505.R11_Do Trong Hop.docx"

VIETNAMESE_TITLE = (
    "XÂY DỰNG HỆ THỐNG PHÁT HIỆN VÀ PHÂN TÍCH XU HƯỚNG TRỰC TUYẾN "
    "TỪ DỮ LIỆU MẠNG XÃ HỘI TIẾNG VIỆT SỬ DỤNG THUẬT TOÁN GOM CỤM "
    "VÀ MÔ HÌNH NGÔN NGỮ LỚN"
)
ENGLISH_TITLE = (
    "Developing an Online Trend Detection and Analysis System from Vietnamese "
    "Social Media Data Using Clustering Algorithms and Large Language Models"
)

TOC_ENTRIES: list[tuple[int, str]] = [
    (0, "TÓM TẮT KHÓA LUẬN"),
    (1, "Chương 1. GIỚI THIỆU ĐỀ TÀI"),
    (2, "1.1. Lý do chọn đề tài"),
    (2, "1.2. Mục tiêu đề tài"),
    (2, "1.3. Đối tượng và phạm vi nghiên cứu"),
    (2, "1.4. Các nghiên cứu và sản phẩm liên quan"),
    (2, "1.5. Phương pháp thực hiện"),
    (2, "1.6. Bố cục khóa luận"),
    (1, "Chương 2. CƠ SỞ LÝ THUYẾT"),
    (2, "2.1. Bài toán phát hiện xu hướng"),
    (2, "2.2. Biểu diễn văn bản (Text Embedding)"),
    (2, "2.3. Gom cụm mật độ và đồ thị"),
    (3, "2.3.1. UMAP, HDBSCAN và c-TF-IDF"),
    (3, "2.3.2. Đồ thị SNN, Louvain và CPM"),
    (2, "2.4. Phát hiện bất thường chuỗi thời gian"),
    (2, "2.5. Mô hình ngôn ngữ lớn (LLM)"),
    (2, "2.6. Công nghệ sử dụng"),
    (3, "2.6.1. Hạ tầng dữ liệu"),
    (3, "2.6.2. Phát triển ứng dụng"),
    (1, "Chương 3. PHÂN TÍCH THIẾT KẾ HỆ THỐNG"),
    (2, "3.1. Đặc tả yêu cầu"),
    (3, "3.1.1. Yêu cầu chức năng"),
    (3, "3.1.2. Yêu cầu phi chức năng"),
    (3, "3.1.3. Quy tắc nghiệp vụ"),
    (2, "3.2. Mô hình hóa Use Case"),
    (3, "3.2.1. Danh sách actor"),
    (3, "3.2.2. Sơ đồ Use Case"),
    (3, "3.2.3. Đặc tả Use Case chính"),
    (2, "3.3. Kiến trúc hệ thống"),
    (3, "3.3.1. Kiến trúc tổng thể"),
    (3, "3.3.2. Tầng thu thập dữ liệu"),
    (3, "3.3.3. API Server"),
    (3, "3.3.4. Website quản trị và website người dùng"),
    (2, "3.4. Thiết kế cơ sở dữ liệu"),
    (3, "3.4.1. Mô hình dữ liệu logic"),
    (3, "3.4.2. Đặc tả cơ sở dữ liệu"),
    (2, "3.5. Thiết kế API"),
    (1, "Chương 4. PHƯƠNG PHÁP PHÁT HIỆN VÀ THEO DÕI VÒNG ĐỜI XU HƯỚNG"),
    (2, "4.1. Pipeline xử lý theo Checkpoint"),
    (2, "4.2. Tiền xử lý và chọn lọc bài viết"),
    (2, "4.3. Phương pháp gom cụm đồ thị hai tầng"),
    (3, "4.3.1. Hạn chế của UMAP và HDBSCAN"),
    (3, "4.3.2. Quy trình gom cụm Valley Carve"),
    (3, "4.3.3. Gom cụm phân tán trên Apache Spark"),
    (2, "4.4. Khớp chủ đề liên chu kỳ"),
    (2, "4.5. Phát hiện đột biến và vòng đời xu hướng"),
    (3, "4.5.1. Phát hiện đột biến bằng Z-score theo khung giờ"),
    (3, "4.5.2. Finite State Machine quản lý vòng đời xu hướng"),
    (2, "4.6. Phân tích xu hướng bằng LLM"),
    (1, "Chương 5. XÂY DỰNG HỆ THỐNG"),
    (2, "5.1. Tổ chức dự án"),
    (2, "5.2. Hiện thực các thành phần cốt lõi"),
    (3, "5.2.1. Tầng thu thập dữ liệu"),
    (3, "5.2.2. Tầng xử lý dữ liệu"),
    (3, "5.2.3. Tầng điều phối (API Server)"),
    (2, "5.3. Giao diện ứng dụng"),
    (3, "5.3.1. Giao diện quản trị"),
    (3, "5.3.2. Giao diện người dùng"),
    (1, "Chương 6. KẾT QUẢ THỰC NGHIỆM"),
    (2, "6.1. Đánh giá phương pháp xử lý dữ liệu"),
    (3, "6.1.1. Thiết lập thực nghiệm"),
    (3, "6.1.2. So sánh Valley Carve với UMAP + HDBSCAN"),
    (3, "6.1.3. Thực nghiệm gom cụm phân tán trên Spark"),
    (3, "6.1.4. Đánh giá vòng đời xu hướng"),
    (3, "6.1.5. Đánh giá phân tích bằng LLM"),
    (2, "6.2. Đánh giá hệ thống phần mềm"),
    (3, "6.2.1. Kiểm thử tự động"),
    (3, "6.2.2. Hiệu năng vận hành"),
    (1, "Chương 7. TỔNG KẾT"),
    (2, "7.1. Kết quả đạt được"),
    (2, "7.2. Ưu điểm và hạn chế"),
    (2, "7.3. Hướng phát triển"),
    (0, "TÀI LIỆU THAM KHẢO"),
]

# Readable plain-text rendering for display math equations in DOCX.
FORMULA_RENDER_MAP: dict[str, str] = {
    r"\cos_{\text{emb}}(\mathbf{u}, \mathbf{v}) = \frac{\mathbf{u} \cdot \mathbf{v}}{\|\mathbf{u}\|_2 \, \|\mathbf{v}\|_2} = \mathbf{u} \cdot \mathbf{v}": (
        "cos_emb(u, v) = (u · v) / (||u||₂ · ||v||₂) = u · v"
    ),
    r"\text{TF-IDF}(t, d) = \text{tf}(t, d) \times \log\left(\frac{N}{\text{df}(t)}\right)": (
        "TF-IDF(t, d) = tf(t, d) × log(N / df(t))"
    ),
    r"W_{t, c} = \text{tf}_{t, c} \times \log\left(1 + \frac{A}{\text{tf}_t}\right)": (
        "W(t, c) = tf(t, c) × log(1 + A / tf(t))"
    ),
    r"w_{\text{SNN}}(u, v) = \bar{S}_{uv} \cdot \frac{|N_k(u) \cap N_k(v)|}{k}": (
        "w_SNN(u, v) = S̄(u, v) · |N_k(u) ∩ N_k(v)| / k"
    ),
    r"H_{\text{CPM}} = \sum_{c} \left( e_c - \gamma \binom{n_c}{2} \right)": (
        "H_CPM = Σ_c [ e_c − γ · C(n_c, 2) ]"
    ),
    r"\phi(S, R) = \frac{\text{cut}(S, R)}{\text{vol}(S)}": (
        "φ(S, R) = cut(S, R) / vol(S)"
    ),
    r"z = \frac{n - E}{\sqrt{E + 1}}": (
        "z = (n − E) / √(E + 1)"
    ),
}


def set_run_font(run, size_pt: int, bold: bool = False, italic: bool = False) -> None:
    """Apply Times New Roman font settings to a run across all Word script families."""
    run.font.name = "Times New Roman"
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor(0, 0, 0)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), "Times New Roman")


def configure_styles(doc: Document) -> None:
    """Configure Normal and Heading 1-3 styles according to UIT Appendix 2 rules."""
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(13)
    normal.font.color.rgb = RGBColor(0, 0, 0)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    heading_specs = [
        ("Heading 1", 14, True, WD_ALIGN_PARAGRAPH.CENTER, 6, 12),
        ("Heading 2", 13, True, WD_ALIGN_PARAGRAPH.LEFT, 10, 6),
        ("Heading 3", 13, True, WD_ALIGN_PARAGRAPH.LEFT, 6, 4),
    ]
    for name, size, bold, align, before, after in heading_specs:
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.bold = bold
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.alignment = align
        style.paragraph_format.line_spacing = 1.5
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)


def set_a4_margins(section, top_cm: float, bottom_cm: float, left_cm: float, right_cm: float) -> None:
    """Set A4 page dimensions and explicit margins in centimeters."""
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(top_cm)
    section.bottom_margin = Cm(bottom_cm)
    section.left_margin = Cm(left_cm)
    section.right_margin = Cm(right_cm)


def set_page_border(section, border_val: str, sz: str, space: str = "24") -> None:
    """Attach a decorative page border to a section (used for outer and inner covers)."""
    sect_pr = section._sectPr
    pg_borders = sect_pr.find(qn("w:pgBorders"))
    if pg_borders is not None:
        sect_pr.remove(pg_borders)
    pg_borders = OxmlElement("w:pgBorders")
    pg_borders.set(qn("w:offsetFrom"), "page")
    for side in ("top", "left", "bottom", "right"):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), border_val)
        edge.set(qn("w:sz"), sz)
        edge.set(qn("w:space"), space)
        edge.set(qn("w:color"), "000000")
        pg_borders.append(edge)
    sect_pr.append(pg_borders)


def add_centered_line(
    doc: Document,
    text: str,
    size_pt: int,
    bold: bool = True,
    italic: bool = False,
    space_before: float = 0,
    space_after: float = 6,
    line_spacing: float = 1.3,
) -> None:
    """Add a centered paragraph with explicit typography and spacing."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing = line_spacing
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(space_after)
    run = p.add_run(text)
    set_run_font(run, size_pt=size_pt, bold=bold, italic=italic)


def clean_inline_math(text: str) -> str:
    """Convert simple inline LaTeX expressions into clean Unicode text."""
    replacements = [
        (r"\|\mathbf{u}\|_2 = \|\mathbf{v}\|_2 = 1", "||u||₂ = ||v||₂ = 1"),
        (r"\text{tf}(t, d)", "tf(t, d)"),
        (r"\text{df}(t)", "df(t)"),
        (r"\text{tf}_{t, c}", "tf(t, c)"),
        (r"\text{tf}_t", "tf(t)"),
        (r"\bar{S}_{uv}", "S̄(u, v)"),
        (r"N_k(u)", "N_k(u)"),
        (r"\phi(S, R)", "φ(S, R)"),
        (r"R = C \setminus S", "R = C \\ S"),
        (r"\alpha \in (0, 1]", "α ∈ (0, 1]"),
        (r"\tilde{s}_t = \alpha s_t + (1 - \alpha)\tilde{s}_{t-1}", "s̃_t = α·s_t + (1 − α)·s̃_(t−1)"),
        (r"\gamma", "γ"),
        (r"\ge", "≥"),
        (r"\le", "≤"),
        (r"e_c", "e_c"),
        (r"n_c", "n_c"),
        (r"s_t", "s_t"),
    ]
    def _replace_math(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        for src, dst in replacements:
            inner = inner.replace(src, dst)
        return inner

    cleaned = re.sub(r"\$([^$]+)\$", _replace_math, text)
    return cleaned.replace(r"\<", "<").replace(r"\>", ">")


def append_inline_runs(paragraph, markdown_text: str, size_pt: int = 13) -> None:
    """Parse inline **bold**, *italic*, and `code` spans into formatted runs."""
    text = clean_inline_math(markdown_text)
    token_pattern = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)")
    for token in token_pattern.split(text):
        if not token:
            continue
        if token.startswith("**") and token.endswith("**"):
            r = paragraph.add_run(token[2:-2])
            set_run_font(r, size_pt, bold=True)
        elif token.startswith("*") and token.endswith("*"):
            r = paragraph.add_run(token[1:-1])
            set_run_font(r, size_pt, italic=True)
        elif token.startswith("`") and token.endswith("`"):
            r = paragraph.add_run(token[1:-1])
            set_run_font(r, size_pt, italic=False)
        else:
            r = paragraph.add_run(token)
            set_run_font(r, size_pt)


def add_formatted_paragraph(
    doc: Document,
    markdown_text: str,
    first_line_indent_cm: float = 1.0,
    left_indent_cm: float = 0.0,
    space_after_pt: float = 6.0,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
) -> None:
    """Render a body paragraph with UIT typography and inline Markdown spans."""
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.left_indent = Cm(left_indent_cm)
    p.paragraph_format.first_line_indent = Cm(first_line_indent_cm)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(space_after_pt)
    append_inline_runs(p, markdown_text, size_pt=13)


def shade_cell(cell, fill_hex: str) -> None:
    """Apply background shading to a table cell."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


TABLE_WIDTH_CM = 15.5

# Explicit column width presets (in cm, summing to 15.5 cm) keyed by header tuple.
TABLE_COL_WIDTH_PRESETS: dict[tuple[str, ...], list[float]] = {
    ("Thuộc tính", "Nội dung"): [3.3, 12.2],
    ("Mã", "Nhóm chức năng", "Mô tả yêu cầu"): [1.7, 3.6, 10.2],
    ("Mã", "Tiêu chí", "Yêu cầu cụ thể"): [1.7, 3.6, 10.2],
    ("Actor", "Loại", "Vai trò chính"): [3.4, 2.3, 9.8],
    ("Mã UC", "Tên Use Case", "Actor chính", "Yêu cầu liên quan"): [1.7, 5.6, 3.8, 4.4],
    ("Tên trường", "Kiểu dữ liệu", "Ràng buộc / Index", "Ý nghĩa"): [3.5, 2.3, 2.9, 6.8],
    ("Nhóm chức năng", "Các Collection tiêu biểu", "Bên ghi chính"): [3.2, 8.8, 3.5],
    ("Nhóm API", "Phương thức", "Đường dẫn", "Chức năng chính"): [2.7, 2.0, 5.5, 5.3],
    ("Tầng kiến trúc", "Công nghệ chính", "Vai trò trong hệ thống"): [3.0, 4.5, 8.0],
}


def compute_column_widths_cm(rows: list[list[str]]) -> list[float]:
    """Return balanced column widths (in cm) summing to TABLE_WIDTH_CM."""
    header = tuple(c.replace("**", "").strip() for c in rows[0])
    if header in TABLE_COL_WIDTH_PRESETS:
        return TABLE_COL_WIDTH_PRESETS[header]

    num_cols = len(rows[0])
    if num_cols == 4 and header[0] == "Tiêu chí so sánh":
        return [3.4, 3.9, 4.1, 4.1]

    # Content-weighted fallback for any other table.
    weights: list[float] = []
    for c_idx in range(num_cols):
        lengths = [len(clean_inline_math(r[c_idx]).replace("<br>", " ")) for r in rows if c_idx < len(r)]
        lengths.sort()
        rep_len = lengths[int(0.8 * (len(lengths) - 1))] if lengths else 10
        weights.append(max(rep_len, 6) ** 0.6)

    total_w = sum(weights) or 1.0
    raw = [max(1.7, TABLE_WIDTH_CM * (w / total_w)) for w in weights]
    scale = TABLE_WIDTH_CM / sum(raw)
    return [round(w * scale, 2) for w in raw]


def apply_fixed_table_widths(table, col_widths_cm: list[float]) -> None:
    """Enforce fixed column widths in Word XML (`tblW`, `tblLayout`, `tblGrid`, `tcW`)."""
    cm_to_dxa = 566.93
    col_dxa = [int(round(w * cm_to_dxa)) for w in col_widths_cm]
    total_dxa = sum(col_dxa)

    table.autofit = False
    tbl_pr = table._tbl.tblPr
    for tag in ("w:tblW", "w:tblLayout", "w:tblCellMar"):
        existing = tbl_pr.find(qn(tag))
        if existing is not None:
            tbl_pr.remove(existing)

    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(total_dxa))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)

    tbl_layout = OxmlElement("w:tblLayout")
    tbl_layout.set(qn("w:type"), "fixed")
    tbl_pr.append(tbl_layout)

    cell_mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", "60"), ("bottom", "60"), ("left", "100"), ("right", "100")):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), val)
        node.set(qn("w:type"), "dxa")
        cell_mar.append(node)
    tbl_pr.append(cell_mar)

    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        table._tbl.remove(tbl_grid)
    new_grid = OxmlElement("w:tblGrid")
    for dxa in col_dxa:
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(dxa))
        new_grid.append(grid_col)
    tbl_pr.addnext(new_grid)

    for r_idx, row in enumerate(table.rows):
        if r_idx == 0:
            tr_pr = row._tr.get_or_add_trPr()
            if tr_pr.find(qn("w:tblHeader")) is None:
                tr_pr.append(OxmlElement("w:tblHeader"))
        for c_idx, dxa in enumerate(col_dxa):
            cell = row.cells[c_idx]
            tc_pr = cell._tc.get_or_add_tcPr()
            existing_w = tc_pr.find(qn("w:tcW"))
            if existing_w is not None:
                tc_pr.remove(existing_w)
            tc_w = OxmlElement("w:tcW")
            tc_w.set(qn("w:w"), str(dxa))
            tc_w.set(qn("w:type"), "dxa")
            tc_pr.insert(0, tc_w)


def add_markdown_table(doc: Document, rows: list[list[str]]) -> None:
    """Render a Markdown table into a formatted Word table with balanced column widths."""
    if not rows:
        return
    num_cols = len(rows[0])
    col_widths_cm = compute_column_widths_cm(rows)
    table = doc.add_table(rows=len(rows), cols=num_cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    apply_fixed_table_widths(table, col_widths_cm)

    for r_idx, row in enumerate(rows):
        for c_idx, cell_text in enumerate(row[:num_cols]):
            cell = table.cell(r_idx, c_idx)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.line_spacing = 1.25
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            if r_idx == 0:
                shade_cell(cell, "E8E8E8")
                r = p.add_run(clean_inline_math(cell_text.replace("**", "")))
                set_run_font(r, 12, bold=True)
            else:
                parts = re.split(r"<br\s*/?>", cell_text)
                for p_idx, part in enumerate(parts):
                    target_p = p if p_idx == 0 else cell.add_paragraph()
                    if p_idx > 0:
                        target_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                        target_p.paragraph_format.line_spacing = 1.25
                        target_p.paragraph_format.space_before = Pt(1)
                        target_p.paragraph_format.space_after = Pt(2)
                    append_inline_runs(target_p, part.strip(), size_pt=12)

    # Vertically merge consecutive identical group labels in column 0 (e.g., API groups).
    r_start = 1
    while r_start < len(rows):
        label = rows[r_start][0].strip() if rows[r_start] else ""
        r_end = r_start
        while (
            label
            and r_end + 1 < len(rows)
            and rows[r_end + 1]
            and rows[r_end + 1][0].strip() == label
        ):
            r_end += 1
        if r_end > r_start:
            top_cell = table.cell(r_start, 0)
            for merge_idx in range(r_start + 1, r_end + 1):
                table.cell(merge_idx, 0).text = ""
            merged = top_cell.merge(table.cell(r_end, 0))
            merged.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        r_start = r_end + 1

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


def add_centered_page_number_footer(section, start_at: int = 1) -> None:
    """Enable centered Arabic page numbering starting at `start_at` in the section footer."""
    sect_pr = section._sectPr
    pg_num_type = sect_pr.find(qn("w:pgNumType"))
    if pg_num_type is None:
        pg_num_type = OxmlElement("w:pgNumType")
        sect_pr.append(pg_num_type)
    pg_num_type.set(qn("w:start"), str(start_at))

    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)

    for fld_type, instr_text in (("begin", None), (None, " PAGE "), ("separate", None), ("end", None)):
        run = p.add_run()
        set_run_font(run, 13)
        if fld_type is not None:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), fld_type)
            run._r.append(el)
        if instr_text is not None:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = instr_text
            run._r.append(el)


def build_outer_cover(doc: Document) -> None:
    """Build Page 1: Outer cover following the UIT Appendix 2 specification."""
    sec0 = doc.sections[0]
    set_a4_margins(sec0, top_cm=2.0, bottom_cm=2.0, left_cm=2.5, right_cm=2.0)
    set_page_border(sec0, border_val="thinThickSmallGap", sz="24")

    add_centered_line(doc, "ĐẠI HỌC QUỐC GIA TP. HỒ CHÍ MINH", 14, bold=True, space_before=6, space_after=4)
    add_centered_line(doc, "TRƯỜNG ĐẠI HỌC CÔNG NGHỆ THÔNG TIN", 16, bold=True, space_after=4)
    add_centered_line(doc, "KHOA CÔNG NGHỆ PHẦN MỀM", 16, bold=True, space_after=54)
    add_centered_line(doc, "QUÁCH GIA KIỆT", 14, bold=True, space_after=54)
    add_centered_line(doc, "KHÓA LUẬN TỐT NGHIỆP", 16, bold=True, space_after=14)
    add_centered_line(doc, VIETNAMESE_TITLE, 18, bold=True, space_after=12, line_spacing=1.35)
    add_centered_line(doc, ENGLISH_TITLE, 15, bold=True, space_after=64, line_spacing=1.3)
    add_centered_line(doc, "CỬ NHÂN NGÀNH KỸ THUẬT PHẦN MỀM", 14, bold=True, space_after=96)
    add_centered_line(doc, "TP. HỒ CHÍ MINH, 2027", 13, bold=True, space_after=0)


def build_inner_cover(doc: Document) -> None:
    """Build Page 2: Inner cover including student ID and supervisor."""
    sec1 = doc.add_section(WD_SECTION.NEW_PAGE)
    set_a4_margins(sec1, top_cm=2.0, bottom_cm=2.0, left_cm=2.5, right_cm=2.0)
    set_page_border(sec1, border_val="double", sz="6")

    add_centered_line(doc, "ĐẠI HỌC QUỐC GIA TP. HỒ CHÍ MINH", 14, bold=True, space_before=6, space_after=4)
    add_centered_line(doc, "TRƯỜNG ĐẠI HỌC CÔNG NGHỆ THÔNG TIN", 16, bold=True, space_after=4)
    add_centered_line(doc, "KHOA CÔNG NGHỆ PHẦN MỀM", 16, bold=True, space_after=36)
    add_centered_line(doc, "QUÁCH GIA KIỆT – 23520819", 14, bold=True, space_after=36)
    add_centered_line(doc, "KHÓA LUẬN TỐT NGHIỆP", 16, bold=True, space_after=14)
    add_centered_line(doc, VIETNAMESE_TITLE, 18, bold=True, space_after=12, line_spacing=1.35)
    add_centered_line(doc, ENGLISH_TITLE, 15, bold=True, space_after=40, line_spacing=1.3)
    add_centered_line(doc, "CỬ NHÂN NGÀNH KỸ THUẬT PHẦN MỀM", 14, bold=True, space_after=36)
    add_centered_line(doc, "GIẢNG VIÊN HƯỚNG DẪN", 14, bold=True, space_after=8)
    add_centered_line(doc, "TS. ĐỖ TRỌNG HỢP", 14, bold=True, space_after=56)
    add_centered_line(doc, "TP. HỒ CHÍ MINH, 2027", 13, bold=True, space_after=0)


ABBREVIATIONS: list[tuple[str, str]] = [
    ("API", "Application Programming Interface — Giao diện lập trình ứng dụng"),
    ("ARI", "Adjusted Rand Index — Chỉ số Rand hiệu chỉnh đánh giá gom cụm"),
    ("ASR", "Automatic Speech Recognition — Nhận dạng giọng nói tự động"),
    ("BLAS", "Basic Linear Algebra Subprograms — Thư viện đại số tuyến tính cơ bản"),
    ("CPM", "Constant Potts Model — Mô hình phát hiện cộng đồng không giới hạn độ phân giải"),
    ("CSR", "Compressed Sparse Row — Định dạng lưu trữ ma trận thưa nén theo hàng"),
    ("c-TF-IDF", "Class-based Term Frequency–Inverse Document Frequency — Trọng số từ khóa theo lớp cụm"),
    ("EMA", "Exponential Moving Average — Trung bình trượt hàm mũ"),
    ("HDBSCAN", "Hierarchical Density-Based Spatial Clustering of Applications with Noise"),
    ("JSON", "JavaScript Object Notation — Định dạng trao đổi dữ liệu có cấu trúc"),
    ("LDA", "Latent Dirichlet Allocation — Mô hình phân bổ Dirichlet ẩn"),
    ("LLM", "Large Language Model — Mô hình ngôn ngữ lớn"),
    ("NMI", "Normalized Mutual Information — Thông tin tương hỗ chuẩn hóa"),
    ("OCR", "Optical Character Recognition — Nhận dạng ký tự quang học"),
    ("OIDC", "OpenID Connect — Giao thức xác thực danh tính trên nền OAuth 2.0"),
    ("RDD", "Resilient Distributed Dataset — Tập dữ liệu phân tán chịu lỗi của Apache Spark"),
    ("RSS", "Really Simple Syndication — Chuẩn cung cấp nguồn tin báo chí điện tử"),
    ("SNN", "Shared Nearest Neighbors — Hàng xóm gần nhất dùng chung"),
    ("SSE", "Server-Sent Events — Cơ chế đẩy sự kiện thời gian thực một chiều từ máy chủ"),
    ("SSR", "Server-Side Rendering — Kết xuất giao diện phía máy chủ"),
    ("TDT", "Topic Detection and Tracking — Phát hiện và theo dõi chủ đề"),
    ("TF-IDF", "Term Frequency–Inverse Document Frequency — Tần suất từ nghịch đảo tần suất văn bản"),
    ("UMAP", "Uniform Manifold Approximation and Projection — Phương pháp giảm chiều phi tuyến"),
]


def collect_captions() -> tuple[list[str], list[str]]:
    """Extract all figure and table captions from chapter Markdown files in order."""
    figures: list[str] = []
    tables: list[str] = []
    for ch_path in sorted(CHAPTERS_DIR.glob("*.md")):
        for raw_line in ch_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line.startswith("**Hình "):
                figures.append(line.replace("**", "").replace("`", ""))
            elif line.startswith("**Bảng "):
                tables.append(line.replace("**", "").replace("`", ""))
    return figures, tables


def add_dotted_list_entries(doc: Document, entries: list[str]) -> None:
    """Render a front-matter list (figures or tables) with right-aligned dotted tab leaders."""
    tab_pos = Cm(15.5)
    for entry in entries:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.line_spacing = 1.35
        p.paragraph_format.tab_stops.add_tab_stop(tab_pos, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(2)
        r = p.add_run(f"{entry}\t")
        set_run_font(r, 13, bold=False)


def build_front_matter(doc: Document) -> None:
    """Build unnumbered front matter: Council Info, Acknowledgements, TOC, and Lists."""
    sec2 = doc.add_section(WD_SECTION.NEW_PAGE)
    set_a4_margins(sec2, top_cm=3.0, bottom_cm=3.5, left_cm=3.5, right_cm=2.0)
    sect_pr = sec2._sectPr
    pg_borders = sect_pr.find(qn("w:pgBorders"))
    if pg_borders is not None:
        sect_pr.remove(pg_borders)

    add_centered_line(doc, "THÔNG TIN HỘI ĐỒNG CHẤM KHÓA LUẬN TỐT NGHIỆP", 14, bold=True, space_after=18)
    add_formatted_paragraph(
        doc,
        "Hội đồng chấm khóa luận tốt nghiệp, thành lập theo Quyết định số "
        "…………………… ngày ………………….. của Hiệu trưởng Trường Đại học Công nghệ Thông tin.",
        first_line_indent_cm=0.0,
        space_after_pt=14.0,
    )
    for line in (
        "1. .......................................................................................... – Chủ tịch.",
        "2. .......................................................................................... – Thư ký.",
        "3. .......................................................................................... – Ủy viên.",
        "4. .......................................................................................... – Ủy viên.",
    ):
        add_formatted_paragraph(doc, line, first_line_indent_cm=0.0, space_after_pt=10.0, align=WD_ALIGN_PARAGRAPH.LEFT)

    doc.add_page_break()
    add_centered_line(doc, "LỜI CẢM ƠN", 14, bold=True, space_after=18)
    for text in (
        "Lời đầu tiên, em xin bày tỏ lòng biết ơn chân thành và sâu sắc đến Ban Giám hiệu "
        "cùng toàn thể quý Thầy Cô Trường Đại học Công nghệ Thông tin – Đại học Quốc gia "
        "TP. Hồ Chí Minh, đặc biệt là quý Thầy Cô Khoa Công nghệ Phần mềm. Những kiến thức "
        "nền tảng vững chắc, tư duy kỹ thuật bài bản và sự tận tâm giảng dạy của quý Thầy Cô "
        "trong suốt quá trình học tập là hành trang vô cùng quý giá giúp em hoàn thành khóa "
        "luận tốt nghiệp này.",
        "Đặc biệt, em xin gửi lời tri ân sâu sắc nhất đến TS. Đỗ Trọng Hợp – Giảng viên "
        "hướng dẫn đã luôn đồng hành, định hướng nghiên cứu khoa học, đóng góp nhiều nhận xét "
        "chuyên môn sắc bén và tạo điều kiện thuận lợi nhất trong suốt quá trình em nghiên cứu "
        "thuật toán và xây dựng hệ thống. Sự chỉ dẫn nghiêm túc và tận tình của Thầy là động "
        "lực lớn giúp đề tài đạt được chất lượng như hiện tại.",
        "Em cũng xin gửi lời cảm ơn đến gia đình và bạn bè đã luôn động viên, chia sẻ và ủng "
        "hộ em cả về tinh thần lẫn thời gian trong suốt giai đoạn thực hiện đề tài.",
        "Mặc dù đã nỗ lực nghiên cứu và triển khai nghiêm túc, do thời gian và kinh nghiệm "
        "thực tế còn những giới hạn nhất định, khóa luận khó tránh khỏi các thiếu sót. Em rất "
        "mong nhận được những ý kiến đóng góp quý báu từ quý Thầy Cô trong Hội đồng để đề tài "
        "được hoàn thiện hơn nữa.",
    ):
        add_formatted_paragraph(doc, text, first_line_indent_cm=1.0, space_after_pt=8.0)

    for text, is_bold, is_italic, before, after in (
        ("TP. Hồ Chí Minh, ngày … tháng … năm 2027", False, True, 18, 4),
        ("Sinh viên thực hiện", True, False, 0, 36),
        ("Quách Gia Kiệt", True, False, 0, 0),
    ):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.line_spacing = 1.3
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        r = p.add_run(text)
        set_run_font(r, 13, bold=is_bold, italic=is_italic)

    doc.add_page_break()
    add_centered_line(doc, "MỤC LỤC", 14, bold=True, space_after=14)
    tab_pos = Cm(15.5)
    for level, title in TOC_ENTRIES:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.line_spacing = 1.35
        p.paragraph_format.tab_stops.add_tab_stop(tab_pos, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        p.paragraph_format.left_indent = Cm(0.0 if level in (0, 1) else (0.6 if level == 2 else 1.2))
        p.paragraph_format.space_before = Pt(4 if level in (0, 1) else 0)
        p.paragraph_format.space_after = Pt(2 if level in (0, 1) else 1)
        r = p.add_run(f"{title}\t")
        set_run_font(r, 13, bold=level in (0, 1))

    figures, tables = collect_captions()

    doc.add_page_break()
    add_centered_line(doc, "DANH MỤC HÌNH", 14, bold=True, space_after=14)
    add_dotted_list_entries(doc, figures)

    doc.add_page_break()
    add_centered_line(doc, "DANH MỤC BẢNG", 14, bold=True, space_after=14)
    add_dotted_list_entries(doc, tables)

    doc.add_page_break()
    add_centered_line(doc, "DANH MỤC TỪ VIẾT TẮT", 14, bold=True, space_after=14)
    abbr_rows = [["Từ viết tắt", "Nghĩa đầy đủ"]] + [[k, v] for k, v in ABBREVIATIONS]
    add_markdown_table(doc, abbr_rows)


def render_markdown_chapter(doc: Document, md_path: Path, page_break_before: bool = True) -> None:
    """Parse and render a chapter Markdown file into the Word document."""
    lines = md_path.read_text(encoding="utf-8").splitlines()
    if page_break_before:
        doc.add_page_break()

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line == "---":
            i += 1
            continue

        # Markdown image ![alt](path)
        img_match = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", line)
        if img_match:
            img_path = (md_path.parent / img_match.group(2).strip()).resolve()
            if img_path.exists():
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(6)
                p.paragraph_format.space_after = Pt(4)
                max_w_cm, max_h_cm = 15.2, 18.5
                width_cm = max_w_cm
                if img_path.suffix.lower() == ".png":
                    header = img_path.read_bytes()[:24]
                    if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n":
                        px_w, px_h = struct.unpack(">II", header[16:24])
                        if px_w > 0 and px_h > 0:
                            est_h = max_w_cm * (px_h / px_w)
                            if est_h > max_h_cm:
                                width_cm = max_h_cm * (px_w / px_h)
                p.add_run().add_picture(str(img_path), width=Cm(width_cm))
            i += 1
            continue

        # Display math block $$...$$
        if line.startswith("$$") and line.endswith("$$") and len(line) > 4:
            expr = line[2:-2].strip()
            rendered = FORMULA_RENDER_MAP.get(expr, expr)
            add_centered_line(doc, rendered, 13, bold=False, italic=True, space_before=4, space_after=8)
            i += 1
            continue

        # Markdown table block
        if line.startswith("|"):
            table_rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                raw = lines[i].strip().strip("|")
                cols = [c.strip() for c in raw.split("|")]
                # Skip separator row like | :--- | :--- |
                if not all(re.fullmatch(r":?-+:?", c) for c in cols if c):
                    table_rows.append(cols)
                i += 1
            add_markdown_table(doc, table_rows)
            continue

        # Headings
        if line.startswith("# "):
            p = doc.add_heading(level=1)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(line[2:].strip())
            set_run_font(r, 14, bold=True)
            i += 1
            continue
        if line.startswith("## "):
            p = doc.add_heading(level=2)
            r = p.add_run(line[3:].strip())
            set_run_font(r, 13, bold=True)
            i += 1
            continue
        if line.startswith("### "):
            p = doc.add_heading(level=3)
            r = p.add_run(line[4:].strip())
            set_run_font(r, 13, bold=True)
            i += 1
            continue

        # Table or figure caption
        if line.startswith("**Bảng ") or line.startswith("**Hình "):
            add_formatted_paragraph(
                doc,
                line,
                first_line_indent_cm=0.0,
                space_after_pt=4.0,
                align=WD_ALIGN_PARAGRAPH.CENTER,
            )
            i += 1
            continue

        # Unordered list item
        if line.startswith("- "):
            add_formatted_paragraph(
                doc,
                "•  " + line[2:].strip(),
                first_line_indent_cm=-0.45,
                left_indent_cm=1.0,
                space_after_pt=4.0,
            )
            i += 1
            continue

        # Ordered list item
        if re.match(r"^\d+\.\s+", line):
            add_formatted_paragraph(
                doc,
                line,
                first_line_indent_cm=-0.55,
                left_indent_cm=1.0,
                space_after_pt=4.0,
            )
            i += 1
            continue

        # IEEE reference entry [1] ...
        if re.match(r"^\[\d+\]\s+", line):
            add_formatted_paragraph(
                doc,
                line,
                first_line_indent_cm=-0.85,
                left_indent_cm=0.85,
                space_after_pt=4.0,
                align=WD_ALIGN_PARAGRAPH.JUSTIFY,
            )
            i += 1
            continue

        # Normal paragraph
        add_formatted_paragraph(doc, line, first_line_indent_cm=1.0, space_after_pt=6.0)
        i += 1


def build_body_sections(doc: Document) -> list[str]:
    """Start numbered body section at page 1 and render Abstract + all chapter files."""
    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    set_a4_margins(sec_body, top_cm=3.0, bottom_cm=3.5, left_cm=3.5, right_cm=2.0)
    sect_pr = sec_body._sectPr
    pg_borders = sect_pr.find(qn("w:pgBorders"))
    if pg_borders is not None:
        sect_pr.remove(pg_borders)
    add_centered_page_number_footer(sec_body, start_at=1)

    chapter_files = sorted(CHAPTERS_DIR.glob("*.md"))
    rendered_names: list[str] = []
    for idx, ch_path in enumerate(chapter_files):
        render_markdown_chapter(doc, ch_path, page_break_before=(idx > 0))
        rendered_names.append(ch_path.name)
    return rendered_names


def main() -> None:
    """Build and save the thesis DOCX report from current Markdown chapters."""
    doc = Document()
    configure_styles(doc)
    build_outer_cover(doc)
    build_inner_cover(doc)
    build_front_matter(doc)
    rendered = build_body_sections(doc)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUTPUT_PATH))
    print(f"Generated: {OUTPUT_PATH}")
    print(f"Rendered chapters: {', '.join(rendered)}")


if __name__ == "__main__":
    main()
