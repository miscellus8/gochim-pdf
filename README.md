# 고침 PDF

윈도우용 PDF 편집 프로그램입니다. 모든 작업은 PC 안에서만 처리하고, 인터넷은 새 버전을 확인할 때만 씁니다.

## 설치
`GochimPDF-Setup-1.0.exe`를 실행합니다. 관리자 권한 없이 현재 사용자에게 설치되며, 제거는 윈도우 설정 > 앱에서 합니다. 설치하지 않고 쓰려면 zip을 풀어 바로 실행해도 됩니다.

## 실행
`고침 PDF\고침 PDF.exe`를 실행합니다. `_internal` 폴더는 프로그램에 필요한 파일이므로 exe와 함께 두어야 합니다.
처음 실행하면 PDF의 '연결 프로그램' 목록과 탐색기의 마우스 오른쪽 단추 메뉴('고침 PDF로 열기')에 자동으로 등록됩니다. 해제는 도움말 > PDF 연결 프로그램 설정에서 할 수 있습니다.

## 다시 빌드
Python 3.13이 설치된 PC에서 `build.bat`을 실행합니다. 빌드용 `.venv` 폴더는 끝난 뒤 지워도 됩니다.

## 새 버전 올리기
프로그램은 켤 때마다 [깃허브 릴리즈](https://github.com/miscellus8/gochim-pdf/releases)를 확인하고, 지금보다 높은 버전이 있으면 업데이트할지 묻습니다.
1. `src/core/paths.py`의 `VERSION`을 올립니다. 버전은 `1.0`, `1.1`처럼 두 자리로 씁니다.
2. `build.bat`을 실행하면 `GochimPDF-1.1.zip`과 `GochimPDF-Setup-1.1.exe`가 만들어집니다. 설치 파일을 만들려면 NSIS 3이 필요합니다.
3. 깃허브에서 새 릴리즈를 만들고 태그를 `1.1`처럼 숫자로 적은 뒤, 이 zip과 설치 파일을 **둘 다** 첨부합니다. 자동 업데이트는 zip을 내려받으므로 zip이 꼭 있어야 합니다. 설명에 적은 글은 업데이트 창에 그대로 보입니다.

베타는 'Set as a pre-release'를 켜거나 태그에 글자를 붙이면(`1.1-beta`) 알림이 뜨지 않습니다. 저장소는 공개 상태여야 합니다.

## 소스 구조
| 위치 | 내용 |
|---|---|
| `src/main.py` | 시작점(한 창에서 여러 문서 열기, 작업 프로세스 분기) |
| `src/core/textmodel.py` | 글상자 인식·배치·PDF 기록 |
| `src/core/pdffont.py`, `fonts.py` | 글꼴 내장과 찾기 |
| `src/core/session.py` | 문서 열기·이력·저장·암호, 자동 저장과 복구 |
| `src/core/tables.py`, `update.py`, `assoc.py` | 표 추출, 자동 업데이트, 윈도우 연결 등록 |
| `src/core/` 나머지 | 페이지, 이미지, 변환, 압축, 비교, OCR, 민감한 정보 제거, 워터마크 |
| `src/ui/home.py` | 첫 화면(작업 단추, 최근 문서 미리보기) |
| `src/ui/options.py`, `panes.py` | 도구 모음 아래 설정 막대, 화면 분할(최대 3개) |
| `src/ui/` 나머지 | 편집 화면, 대화상자, 문서 비교, 도움말 풍선 |
| `tests/` | 자동 테스트: `test_engine.py`, `test_ui.py`, `test_new.py`, `test_menu.py` 순서로 실행(`test_menu.py`는 메뉴의 모든 기능을 창까지 띄워 끝까지 실행). `test_ui.py 문서1.pdf 문서2.pdf`처럼 실제 문서를 넣으면 그 문서로 비교·편집도 확인 |
| `installer.nsi` | 설치 파일 |
| `tools/make_setup_image.py` | 설치 화면 그림 생성 |
| `tools/make_icon.py` | 앱 아이콘 생성 |

## 사용한 오픈소스
PyMuPDF(AGPL-3.0), PySide6/Qt(LGPL-3.0), PP-OCR 모델(Apache-2.0), ONNX Runtime(MIT), fontTools(MIT), Pretendard(OFL-1.1)
다른 사람에게 배포하려면 PyMuPDF의 AGPL 조건(소스 공개 등)을 확인해야 합니다.
