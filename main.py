"""Entry point for 개인정보 익명화 도구."""
# 실행: python main.py (GUI). 명령줄 일괄처리는 batch.py
import sys
from app import RenamekorApp

if __name__ == "__main__":
    app = RenamekorApp()
    app.mainloop()
