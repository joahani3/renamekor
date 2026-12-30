"""화면 색·글꼴. 밝은 '교정지' 테마: 색은 상태 표시에만 쓰고, 치환된 값은 검은 가림 막대로 보여준다."""
import customtkinter as ctk

# [수정] 화면 색은 여기서만 바꾼다.
PAPER = '#C9CFD6'     # 창 바탕
PANEL = '#DFE3E8'     # 탭 안쪽 작업 영역
SHEET = '#F6F7F8'     # 읽고 쓰는 곳: 입력·목록·결과 카드
HEAD = '#E9ECEF'      # 결과 카드 제목줄
HOVER = '#CDD3DA'
LINE = '#AEB6BF'
INK = '#17191C'
MUTED = '#474E57'
ACCENT = '#1D4E89'    # 주요 동작
ACCENT_HOVER = '#163C6A'
WARN = '#8A4B00'      # 확인 필요
WARN_BG = '#FFF1D6'
FAIL = '#B3261E'      # 실패
FAIL_BG = '#FCE8E6'

# [수정] 글꼴·크기
FAMILY = 'Malgun Gothic'
FONT_NORMAL = (FAMILY, 12)
FONT_BOLD = (FAMILY, 12, 'bold')
FONT_TITLE = (FAMILY, 14, 'bold')
FONT_SMALL = (FAMILY, 11)

# 보조 버튼: 테두리만 있는 형태
SECONDARY = dict(fg_color=SHEET, hover_color=HOVER, text_color=INK,
                 text_color_disabled='#A0A6AD', border_width=1, border_color=LINE)
DANGER = {**SECONDARY, 'text_color': FAIL, 'hover_color': FAIL_BG}

# tk.Listbox는 CTk 테마를 따르지 않는다
LISTBOX = dict(bg=SHEET, fg=INK, selectbackground=ACCENT, selectforeground=SHEET,
               borderwidth=0, highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)


def apply():
    """위젯을 만들기 전에 한 번 호출한다."""
    ctk.set_appearance_mode('light')
    ctk.set_default_color_theme('blue')
    overrides = {
        'CTk': dict(fg_color=PAPER),
        'CTkToplevel': dict(fg_color=PAPER),
        'CTkFrame': dict(fg_color=PANEL, top_fg_color=PANEL, border_color=LINE),
        'CTkLabel': dict(text_color=INK),
        'CTkButton': dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=SHEET),
        'CTkCheckBox': dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=INK,
                            border_color='#8A9199', checkmark_color=SHEET),
        'CTkEntry': dict(fg_color=SHEET, text_color=INK, border_color=LINE),
        'CTkTextbox': dict(fg_color=SHEET, text_color=INK, border_color=LINE),
        'CTkProgressBar': dict(fg_color=LINE, progress_color=ACCENT),
        'CTkOptionMenu': dict(fg_color=SHEET, button_color=HOVER, button_hover_color=LINE,
                              text_color=INK),
        'CTkSegmentedButton': dict(fg_color=HOVER, selected_color=SHEET, selected_hover_color=SHEET,
                                   unselected_color=HOVER, unselected_hover_color=LINE, text_color=INK),
    }
    for widget, values in overrides.items():
        ctk.ThemeManager.theme[widget].update(values)
