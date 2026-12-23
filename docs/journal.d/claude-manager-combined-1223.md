## 2026-12-23 — Manager PR 여러 개를 하나로 합쳤다

- 따로 열려 있던 PR을 원래 PR마다 병합 커밋 하나로 넣었다. 문제가 나오면 그 병합 커밋만 되돌린다.
- 전체 시험과 Docker 통합 시험은 합친 head에서 한 번 돌리고 결과를 PR에 적는다.
- forest 등록 문서의 일정 켜기를 지금 결정에 맞췄다. 세 작업을 한 번씩 받은 뒤 일정 세 개와 재실행 센서를 함께 켠다.
- Map과 geo의 관리 화면이 외부 API 키를 암호화해 저장할 수 있게 암호화 키를 넘긴다. Map은 API와 Dagster code-server
  (`KOR_TRAVEL_MAP_CREDENTIAL_ENCRYPTION_KEY`), geo는 API(`KOR_TRAVEL_GEO_CREDENTIAL_ENCRYPTION_KEY`)만 받는다.
  없어도 기동과 compose는 그대로이고 저장만 막힌다. Manager를 두 번 설치하지 않으려고 여기에 함께 넣었다.
