# Zoe-Choi.github.io

Jekyll 기반 GitHub Pages 블로그입니다.

## Local

```powershell
& 'D:\Ruby32-x64\bin\bundle.bat' install
& 'D:\Ruby32-x64\bin\ruby.exe' -rbundler/setup 'D:\Ruby32-x64\lib\ruby\gems\3.2.0\gems\jekyll-4.3.2\exe\jekyll' serve
```

## Notes

`notes/`는 `scripts/build_notes.py`가 생성한다. 원본은 `Zoe-Choi/obsidian_public` 저장소의 `개념/`과 `문서/` 노트다. `문서/` 노트는 가이드로 표시한다.

```powershell
python scripts/build_notes.py              # GitHub에서 clone 후 빌드
python scripts/build_notes.py --src <dir>  # 로컬 checkout 사용
```

- frontmatter에 `publish: true`가 있는 노트만 빌드
- ```mermaid 블록은 mermaid.js로 그림 렌더링
- 발행 전 검사: `scripts/publish_guard.py`
  - 차단: IP, 이메일, 전화번호, 주민번호, 카드번호, 자격 증명, 홈 경로 + 로컬 비공개 denylist
  - denylist 위치: `~/.config/blog-publish/denylist.txt` 또는 `BLOG_DENYLIST`. 저장소에 커밋 금지. 없으면 빌드 중단
  - 경고: `우리`, `현재`, `운영 서버` 등과 수치가 같은 줄에 있으면 출력
  - 새로 추가되거나 바뀐 페이지 목록 확인 후 `y` 입력 또는 `--yes`로 기록
- 블로그 전용 수정: 원본 노트에 아래 주석 사용. Obsidian 화면에는 원문만 보임
  - `<!-- blog:skip -->` ~ `<!-- /blog:skip -->`: 블로그에서 제외
  - `<!-- blog:only` 줄바꿈 대체 내용 줄바꿈 `-->`: 블로그에만 표시
  - 표 안에는 넣지 않고 표 전체를 감쌀 것
- push 전 최종 검사: `git config core.hooksPath .githooks` 1회 설정 후 `pre-push`가 `scripts/check_publish.py` 실행
- 노트 페이지마다 description, canonical, OG meta 생성. 루트에 `sitemap.xml`, `robots.txt` 생성
- `index.html`의 `notes:teaser` 마커 사이에 최근 노트 3개를 채운다
