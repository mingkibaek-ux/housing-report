# 이용 기록 서버 (Cloudflare Worker, 무료)

- 기능: ① 직전 이용자가 연 법정동을 다음 방문자의 첫 화면으로 ② 관리자 전용 접속자 현황(stats.html)
- 저장 항목: 시각, 브라우저별 임의 ID, 방문/지역 선택/다운로드 구분, PC·모바일, 지역. IP·이름 등 개인정보는 저장하지 않음
- 설정: Worker 에 worker.js 붙여넣기 → D1 데이터베이스를 변수명 `DB` 로 연결 → 비밀값 `ADMIN_KEY` 추가
- 사이트 연결: index.html 과 stats.html 의 `const API=''` 에 Worker 주소 입력
